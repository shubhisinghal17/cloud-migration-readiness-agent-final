import json
import queue
import threading
from pathlib import Path
from typing import Any, Literal

import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent.agent_loop import MODEL_NAME, OLLAMA_URL, run_readiness_agent
from agent.mock_agent import build_deterministic_walkthrough
from tools.inspection_tools import (
    CLOUD_COMPLIANT_RUNTIMES,
    DB_BASE_MONTHLY_USD,
    DB_STORAGE_GB_MONTHLY_USD,
    ENVIRONMENT_MULTIPLIER,
    MEMORY_GB_MONTHLY_USD,
    VCPU_MONTHLY_USD,
    compute_expected_ground_truth,
    estimate_cloud_cost,
    load_inventory,
)

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
FULL_REPORT_PATH = BASE_DIR / "full_migration_report.json"

app = FastAPI(
    title="Cloud Migration Readiness Review API",
    description="Sense-Think-Act pre-migration audit API with deterministic guardrails and cost estimation.",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuditRequest(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    spec_override: dict[str, Any] | None = None
    simulate_recovery: bool = False


class CustomAuditRequest(BaseModel):
    app_id: str = Field(default="CUSTOM-01", min_length=1)
    mode: Literal["mock", "live"] = "mock"
    spec: dict[str, Any]


class PortfolioAuditRequest(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    save_report: bool = True


def _build_recovery_walkthrough(app_id: str, inventory: dict | None = None) -> list[str]:
    """Prepends an invalid action and premature declare_assessment to demonstrate guardrail recovery."""
    normal = build_deterministic_walkthrough(app_id, inventory=inventory)
    invalid_step = json.dumps({"action": "deploy_to_aws", "argument": {"app_id": app_id}})
    premature_step = json.dumps({
        "action": "declare_assessment",
        "argument": {
            "app_id": app_id,
            "status": "READY_FOR_REVIEW",
            "missing_or_unknown_fields": [],
            "rationale": "Overview looks compliant; attempting early declaration.",
        },
    })
    return [invalid_step, normal[0], premature_step, *normal[1:]]


def _load_saved_reports() -> dict[str, dict]:
    if not FULL_REPORT_PATH.exists():
        return {}
    try:
        with open(FULL_REPORT_PATH, "r", encoding="utf-8") as f:
            items = json.load(f)
        return {item["app_id"]: item for item in items if "app_id" in item}
    except Exception:
        return {}


@app.get("/api/health")
def health_check():
    ollama_base = OLLAMA_URL.rsplit("/api/", 1)[0]
    ollama_available = False
    model_installed = False
    try:
        resp = requests.get(f"{ollama_base}/api/tags", timeout=1.5)
        if resp.ok:
            ollama_available = True
            models = [m.get("name", "") for m in resp.json().get("models", [])]
            model_installed = any(MODEL_NAME in m for m in models)
    except Exception:
        pass

    return {
        "status": "ok",
        "model": MODEL_NAME,
        "ollama_available": ollama_available,
        "model_installed": model_installed,
    }


@app.get("/api/apps")
def list_apps():
    inventory = load_inventory()
    saved_reports = _load_saved_reports()

    apps = []
    for app_id in sorted(inventory.keys()):
        spec = inventory[app_id]
        truth = compute_expected_ground_truth(app_id, inventory=inventory)
        cost_res = estimate_cloud_cost(app_id, inventory=inventory)
        saved = saved_reports.get(app_id)
        apps.append({
            "app_id": app_id,
            "name": spec.get("name", "Unnamed Workload"),
            "owner": spec.get("owner", "Unassigned"),
            "spec": spec,
            "ground_truth": truth,
            "cost_estimate": cost_res.get("cost_breakdown"),
            "saved_audit": {
                "summary": saved.get("summary"),
                "trace": saved.get("trace"),
            } if saved else None,
        })

    return {
        "count": len(apps),
        "apps": apps,
        "baselines": {
            "compliant_runtimes": CLOUD_COMPLIANT_RUNTIMES,
            "pricing": {
                "vcpu_monthly_usd": VCPU_MONTHLY_USD,
                "memory_gb_monthly_usd": MEMORY_GB_MONTHLY_USD,
                "db_storage_gb_monthly_usd": DB_STORAGE_GB_MONTHLY_USD,
                "db_base_monthly_usd": DB_BASE_MONTHLY_USD,
                "environment_multiplier": ENVIRONMENT_MULTIPLIER,
            },
        },
    }


@app.post("/api/audit/portfolio")
def audit_portfolio(req: PortfolioAuditRequest):
    inventory = load_inventory()
    results = []

    for app_id in sorted(inventory.keys()):
        spec = inventory[app_id]
        mock_seq = None if req.mode == "live" else build_deterministic_walkthrough(app_id, inventory=inventory)
        summary, trace = run_readiness_agent(app_id, mock_responses=mock_seq, inventory=inventory)
        results.append({
            "app_id": app_id,
            "name": spec.get("name", "Unnamed Workload"),
            "owner": spec.get("owner", "Unassigned"),
            "summary": summary,
            "trace": trace,
        })

    if req.save_report:
        with open(FULL_REPORT_PATH, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)

    decisions = [(r["summary"].get("assessment") or {}).get("status") for r in results]
    ready_cost = sum(
        (r["summary"].get("cost_estimate") or {}).get("total_monthly_usd", 0.0)
        for r in results
        if (r["summary"].get("assessment") or {}).get("status") == "READY_FOR_REVIEW"
        and r["summary"].get("cost_estimate")
    )

    return {
        "mode": req.mode,
        "metrics": {
            "total": len(results),
            "ready": sum(1 for d in decisions if d == "READY_FOR_REVIEW"),
            "blocked": sum(1 for d in decisions if d == "NOT_READY"),
            "incomplete": sum(1 for d in decisions if d == "NEEDS_MORE_INFO"),
            "ready_monthly_cost_usd": round(ready_cost, 2),
        },
        "results": results,
    }


@app.post("/api/audit/custom")
def audit_custom_app(req: CustomAuditRequest):
    custom_inventory = {req.app_id: req.spec}
    mock_seq = None if req.mode == "live" else build_deterministic_walkthrough(req.app_id, inventory=custom_inventory)
    summary, trace = run_readiness_agent(req.app_id, mock_responses=mock_seq, inventory=custom_inventory)
    truth = compute_expected_ground_truth(req.app_id, inventory=custom_inventory)
    return {
        "app_id": req.app_id,
        "spec": req.spec,
        "ground_truth": truth,
        "summary": summary,
        "trace": trace,
    }


@app.post("/api/audit/{app_id}")
def audit_single_app(app_id: str, req: AuditRequest):
    inventory = load_inventory()
    if app_id not in inventory and req.spec_override is None:
        raise HTTPException(status_code=404, detail=f"Application '{app_id}' not found in inventory.")

    if req.spec_override is not None:
        inventory[app_id] = req.spec_override

    if req.mode == "live":
        mock_seq = None
    elif req.simulate_recovery:
        mock_seq = _build_recovery_walkthrough(app_id, inventory=inventory)
    else:
        mock_seq = build_deterministic_walkthrough(app_id, inventory=inventory)

    summary, trace = run_readiness_agent(app_id, mock_responses=mock_seq, inventory=inventory)
    truth = compute_expected_ground_truth(app_id, inventory=inventory)

    return {
        "app_id": app_id,
        "spec": inventory[app_id],
        "ground_truth": truth,
        "summary": summary,
        "trace": trace,
    }


@app.get("/api/audit/{app_id}/stream")
def stream_single_app(
    app_id: str,
    mode: Literal["mock", "live"] = Query("mock"),
    simulate_recovery: bool = Query(False),
):
    inventory = load_inventory()
    if app_id not in inventory:
        raise HTTPException(status_code=404, detail=f"Application '{app_id}' not found in inventory.")

    if mode == "live":
        mock_seq = None
    elif simulate_recovery:
        mock_seq = _build_recovery_walkthrough(app_id, inventory=inventory)
    else:
        mock_seq = build_deterministic_walkthrough(app_id, inventory=inventory)

    event_queue: queue.Queue[dict | None] = queue.Queue()

    def on_step(step_entry: dict):
        event_queue.put({"type": "step", "data": step_entry})

    def worker():
        try:
            summary, trace = run_readiness_agent(
                app_id,
                mock_responses=mock_seq,
                inventory=inventory,
                on_step=on_step,
            )
            truth = compute_expected_ground_truth(app_id, inventory=inventory)
            event_queue.put({
                "type": "done",
                "data": {
                    "app_id": app_id,
                    "spec": inventory[app_id],
                    "ground_truth": truth,
                    "summary": summary,
                    "trace": trace,
                },
            })
        except Exception as exc:
            event_queue.put({"type": "error", "data": {"message": str(exc)}})
        finally:
            event_queue.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            item = event_queue.get()
            if item is None:
                break
            yield f"event: {item['type']}\ndata: {json.dumps(item['data'])}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
else:
    @app.get("/")
    def root_info():
        return {
            "message": "Cloud Migration Readiness Review API is running. Build frontend/dist to serve the React UI.",
            "docs_url": "/docs",
        }
