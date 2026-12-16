import json
from pathlib import Path


INVENTORY_PATH = Path(__file__).resolve().parent.parent / "data" / "inventory.json"

# Ground truth baseline rules for pre-migration review
CLOUD_COMPLIANT_RUNTIMES = ["Node.js 18.x", "Node.js 20.x", "Python 3.10", "Python 3.11", "Go 1.22", "Java 21"]
DISQUALIFYING_SECURITY_ISSUES = ["hardcoded_secrets", "tls_version_1.0", "tls_version_1.1"]

# Deterministic cloud pricing catalog (USD / month)
VCPU_MONTHLY_USD = 24.0
MEMORY_GB_MONTHLY_USD = 4.5
DB_STORAGE_GB_MONTHLY_USD = 0.15
DB_BASE_MONTHLY_USD = {
    "PostgreSQL": 45.0,
    "MySQL": 40.0,
    "MongoDB": 55.0,
    "Microsoft SQL Server": 120.0,
    "Oracle Database": 220.0,
    "IBM DB2": 200.0,
}
ENVIRONMENT_MULTIPLIER = {
    "production": 1.25,
    "staging": 1.0,
    "development": 0.75,
}
MIN_FLOOR_SIZING = {
    "vcpu": 1.0,
    "memory_gb": 2.0,
    "instances": 1,
    "db_storage_gb": 20.0,
    "environment": "production",
}
MIN_DB_BASE_MONTHLY_USD = 40.0


def load_inventory() -> dict:
    if not INVENTORY_PATH.exists():
        raise FileNotFoundError(f"Inventory file not found at {INVENTORY_PATH}")
    with open(INVENTORY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _get_inventory(inventory: dict | None = None) -> dict:
    return inventory if inventory is not None else load_inventory()


def _is_missing_val(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() in ("", "Unknown"):
        return True
    return False


def inspect_app_overview(app_id: str, inventory: dict | None = None) -> dict:
    """Inspects runtime and framework specifications."""
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"ok": False, "observation": f"App ID '{app_id}' not found in inventory."}

    app = inv[app_id]
    runtime = app.get("runtime")
    framework = app.get("framework")

    if _is_missing_val(runtime) or _is_missing_val(framework):
        return {
            "ok": True,
            "status": "INCOMPLETE",
            "observation": f"Record exists but runtime specifications are incomplete: runtime={runtime}, framework={framework}."
        }

    is_supported = any(supported in runtime for supported in CLOUD_COMPLIANT_RUNTIMES)
    return {
        "ok": True,
        "status": "VALID" if is_supported else "DEPRECATED",
        "observation": f"Runtime: {runtime}, Framework: {framework}. Target runtime cloud support: {is_supported}."
    }


def inspect_dependencies(app_id: str, inventory: dict | None = None) -> dict:
    """Inspects package dependencies and flags missing manifests."""
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"ok": False, "observation": f"App ID '{app_id}' not found in inventory."}

    deps = inv[app_id].get("dependencies")
    if deps is None:
        return {
            "ok": True,
            "status": "MISSING_DATA",
            "observation": "CRITICAL: Dependency list is NULL or manifest not recorded in inventory."
        }
    if len(deps) == 0:
        return {
            "ok": True,
            "status": "EMPTY",
            "observation": "Dependency manifest is empty (0 third-party packages declared)."
        }

    deprecated_pkgs = [p for p in deps if "legacy" in p or "activex" in p or "pycrypto" in p]
    return {
        "ok": True,
        "status": "DEPRECATED_DEPENDENCIES" if deprecated_pkgs else "OK",
        "observation": f"Found {len(deps)} dependencies: {deps}. Blocked/legacy packages: {deprecated_pkgs}."
    }


def inspect_database(app_id: str, inventory: dict | None = None) -> dict:
    """Inspects database engine, version, and managed cloud target feasibility."""
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"ok": False, "observation": f"App ID '{app_id}' not found in inventory."}

    db = inv[app_id].get("database")
    if (
        not db
        or _is_missing_val(db.get("type"))
        or _is_missing_val(db.get("version"))
        or db.get("managed_cloud_supported") is None
    ):
        return {
            "ok": True,
            "status": "MISSING_DATA",
            "observation": "Database configuration is unknown or lacks version/managed service support flags."
        }

    supported = db.get("managed_cloud_supported")
    return {
        "ok": True,
        "status": "COMPATIBLE" if supported else "INCOMPATIBLE",
        "observation": f"Database: {db.get('type')} v{db.get('version')}. Direct managed cloud compatibility: {supported}."
    }


def inspect_security(app_id: str, inventory: dict | None = None) -> dict:
    """Inspects authentication standard, TLS minimum, and secrets management."""
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"ok": False, "observation": f"App ID '{app_id}' not found in inventory."}

    sec = inv[app_id].get("security")
    if sec is None:
        return {
            "ok": True,
            "status": "MISSING_DATA",
            "observation": "CRITICAL: Security profile is completely undocumented in inventory."
        }

    issues = []
    missing_fields = []

    tls_version = sec.get("tls_version")
    if _is_missing_val(tls_version):
        missing_fields.append("tls_version")
    elif tls_version in ["1.0", "1.1"]:
        issues.append(f"Insecure TLS version: {tls_version}")

    auth_standard = sec.get("auth_standard")
    if _is_missing_val(auth_standard):
        missing_fields.append("auth_standard")
    elif auth_standard in ["NTLM / Basic Auth", "Basic Auth"]:
        issues.append(f"Legacy authentication protocol: {auth_standard}")

    if sec.get("hardcoded_secrets") is None:
        missing_fields.append("hardcoded_secrets")
    elif sec.get("hardcoded_secrets") is True:
        issues.append("Hardcoded secrets detected in repository")

    if missing_fields:
        return {
            "ok": True,
            "status": "INCOMPLETE",
            "observation": f"Security specs partially missing: {missing_fields}. Detected issues: {issues}."
        }

    return {
        "ok": True,
        "status": "FLAGGED" if issues else "CLEAR",
        "observation": f"Security specs: TLS={tls_version}, Auth={auth_standard}, SecretsClean={not sec.get('hardcoded_secrets')}. Issues: {issues}."
    }


def _build_missing_cost_info(app: dict, truth: dict, missing_sizing_keys: list[str], infra_missing_all: bool) -> list[str]:
    """Lists missing metadata that would improve cost estimation accuracy for incomplete apps."""
    items = []
    if infra_missing_all:
        items.append("Full infrastructure sizing (vCPU, memory, instance count, DB storage, environment)")
    elif missing_sizing_keys:
        labels = {
            "vcpu": "vCPU per instance",
            "memory_gb": "memory (GB) per instance",
            "instances": "instance count",
            "db_storage_gb": "database storage (GB)",
            "environment": "target environment tier",
        }
        readable = [labels.get(k, k) for k in missing_sizing_keys]
        items.append(f"Infrastructure sizing: {', '.join(readable)}")

    missing = set(truth.get("missing_fields", []))
    if "database" in missing or "database.type" in missing:
        items.append("Database engine type (determines managed DB base pricing)")
    if "database.version" in missing or "database.managed_cloud_supported" in missing:
        items.append("Database version & managed-cloud eligibility (managed vs. self-hosted cost)")
    if "runtime" in missing or "framework" in missing:
        rf = [f for f in ("runtime", "framework") if f in missing]
        items.append(f"{'/'.join(rf).capitalize()} specification (affects compute/container sizing)")
    if "dependencies" in missing:
        items.append("Dependency manifest (flags legacy OS/runtime overhead)")

    sec_missing = sorted(f for f in missing if f == "security" or f.startswith("security."))
    if sec_missing:
        items.append(f"Security profile ({', '.join(sec_missing)} — affects KMS, WAF/TLS proxy, and IAM costs)")

    return items


def _build_extra_infra_needed(app: dict) -> list[str]:
    """Lists extra infrastructure details required to calculate real migration cost for blocked apps."""
    extra = []

    runtime = app.get("runtime")
    if not _is_missing_val(runtime) and not any(s in runtime for s in CLOUD_COMPLIANT_RUNTIMES):
        extra.append("Target VM/container host architecture & extended-support OS licensing for legacy runtime")

    deps = app.get("dependencies") or []
    if any("legacy" in p or "activex" in p or "pycrypto" in p for p in deps):
        extra.append("Specialized OS/COM host tier or refactoring staging infrastructure for blocked packages")

    db = app.get("database") or {}
    if db.get("managed_cloud_supported") is False:
        extra.append("Self-managed DB compute/IOPS sizing, commercial license (BYOL), HA replication & backup storage")

    sec = app.get("security") or {}
    if sec.get("tls_version") in ["1.0", "1.1"]:
        extra.append("Managed load balancer / TLS 1.2+ termination proxy tier & certificate infrastructure")
    if sec.get("auth_standard") in ["NTLM / Basic Auth", "Basic Auth"]:
        extra.append("Identity gateway / reverse proxy or Active Directory connector infrastructure")
    if sec.get("hardcoded_secrets") is True:
        extra.append("Cloud Secrets Manager / KMS vault tier & secret-rotation automation footprint")

    return extra


def estimate_cloud_cost(app_id: str, inventory: dict | None = None) -> dict:
    """
    Deterministically estimates monthly cloud hosting cost across all 3 readiness categories:
    - READY_FOR_REVIEW: Standard estimate from complete sizing & technical specs.
    - NEEDS_MORE_INFO: Minimum estimated cost (using floor defaults for any null sizing fields)
      that could change, plus missing_cost_info explaining what data is needed to refine it.
    - NOT_READY: Minimum baseline hosting cost, plus extra_infra_info_needed explaining what
      additional infrastructure details are required for the real migration cost.
    """
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"ok": False, "observation": f"App ID '{app_id}' not found in inventory."}

    app = inv[app_id]
    truth = compute_expected_ground_truth(app_id, inventory=inv)
    expected_status = truth.get("expected_status") or "NEEDS_MORE_INFO"

    infra = app.get("infrastructure")
    infra_missing_all = not infra
    sizing_keys = ["vcpu", "memory_gb", "instances", "db_storage_gb"]
    missing_sizing_keys = (
        list(sizing_keys) + ["environment"]
        if infra_missing_all
        else [k for k in sizing_keys if infra.get(k) is None]
    )

    used_floor_defaults = {}
    if infra_missing_all:
        vcpu = MIN_FLOOR_SIZING["vcpu"]
        memory_gb = MIN_FLOOR_SIZING["memory_gb"]
        instances = MIN_FLOOR_SIZING["instances"]
        db_storage_gb = MIN_FLOOR_SIZING["db_storage_gb"]
        environment = MIN_FLOOR_SIZING["environment"]
        used_floor_defaults = dict(MIN_FLOOR_SIZING)
    else:
        vcpu = float(infra["vcpu"]) if infra.get("vcpu") is not None else MIN_FLOOR_SIZING["vcpu"]
        memory_gb = float(infra["memory_gb"]) if infra.get("memory_gb") is not None else MIN_FLOOR_SIZING["memory_gb"]
        instances = int(infra["instances"]) if infra.get("instances") is not None else MIN_FLOOR_SIZING["instances"]
        db_storage_gb = float(infra["db_storage_gb"]) if infra.get("db_storage_gb") is not None else MIN_FLOOR_SIZING["db_storage_gb"]
        environment = (infra.get("environment") or MIN_FLOOR_SIZING["environment"]).lower()
        for k in missing_sizing_keys:
            used_floor_defaults[k] = MIN_FLOOR_SIZING[k]

    env_mult = ENVIRONMENT_MULTIPLIER.get(environment, 1.0)

    db = app.get("database") or {}
    db_type = db.get("type")
    if _is_missing_val(db_type):
        db_base = MIN_DB_BASE_MONTHLY_USD
        used_floor_defaults["database.type"] = f"min_db_base (${MIN_DB_BASE_MONTHLY_USD:.0f})"
    else:
        db_base = DB_BASE_MONTHLY_USD.get(db_type, 50.0)

    compute_monthly = round((vcpu * VCPU_MONTHLY_USD + memory_gb * MEMORY_GB_MONTHLY_USD) * instances * env_mult, 2)
    database_monthly = round((db_base + db_storage_gb * DB_STORAGE_GB_MONTHLY_USD) * env_mult, 2)
    total_monthly = round(compute_monthly + database_monthly, 2)
    low_monthly = round(total_monthly * 0.85, 2)
    high_monthly = round(total_monthly * 1.15, 2)
    annual_usd = round(total_monthly * 12, 2)

    missing_cost_info = []
    extra_infra_info_needed = []

    if expected_status == "NEEDS_MORE_INFO" or missing_sizing_keys:
        estimate_type = "MINIMUM_ESTIMATE"
        is_minimum = True
        cost_status = "MINIMUM_ESTIMATE"
        cost_note = "Minimum estimated cost — could change once missing information is provided."
        missing_cost_info = _build_missing_cost_info(app, truth, missing_sizing_keys, infra_missing_all)
    elif expected_status == "NOT_READY":
        estimate_type = "MINIMUM_BASELINE"
        is_minimum = True
        cost_status = "MINIMUM_BASELINE"
        cost_note = "Minimum baseline cost — extra infrastructure details are needed to estimate the real migration cost."
        extra_infra_info_needed = _build_extra_infra_needed(app)
    else:
        estimate_type = "STANDARD"
        is_minimum = False
        cost_status = "ESTIMATED"
        cost_note = "Standard estimate based on complete technical and sizing specifications."

    breakdown = {
        "estimate_type": estimate_type,
        "is_minimum_estimate": is_minimum,
        "cost_note": cost_note,
        "environment": environment,
        "env_multiplier": env_mult,
        "compute_monthly_usd": compute_monthly,
        "database_monthly_usd": database_monthly,
        "total_monthly_usd": total_monthly,
        "range_monthly_usd": [low_monthly, high_monthly],
        "annual_usd": annual_usd,
        "missing_cost_info": missing_cost_info,
        "extra_infra_info_needed": extra_infra_info_needed,
        "used_floor_defaults": used_floor_defaults,
    }

    if estimate_type == "MINIMUM_ESTIMATE":
        obs = (
            f"Minimum estimated monthly cloud cost ({environment}, {instances}x {int(vcpu)}vCPU/{int(memory_gb)}GB, "
            f"{int(db_storage_gb)}GB DB): Min. ${total_monthly:.2f}/mo (subject to change; compute=${compute_monthly:.2f}, "
            f"db=${database_monthly:.2f}, annual=${annual_usd:.2f}). "
            f"Missing info to refine cost: {'; '.join(missing_cost_info)}."
        )
    elif estimate_type == "MINIMUM_BASELINE":
        obs = (
            f"Minimum baseline monthly cloud cost ({environment}, {instances}x {int(vcpu)}vCPU/{int(memory_gb)}GB, "
            f"{int(db_storage_gb)}GB DB): Min. ${total_monthly:.2f}/mo (compute=${compute_monthly:.2f}, "
            f"db=${database_monthly:.2f}, annual=${annual_usd:.2f}). "
            f"Extra infrastructure info needed for real cost: {'; '.join(extra_infra_info_needed)}."
        )
    else:
        obs = (
            f"Estimated monthly cloud cost ({environment}, {instances}x {int(vcpu)}vCPU/{int(memory_gb)}GB, "
            f"{int(db_storage_gb)}GB DB): ${total_monthly:.2f}/mo (range ${low_monthly:.2f}-${high_monthly:.2f}, "
            f"compute=${compute_monthly:.2f}, db=${database_monthly:.2f}, annual=${annual_usd:.2f})."
        )

    return {
        "ok": True,
        "status": cost_status,
        "cost_breakdown": breakdown,
        "observation": obs,
    }


def compute_expected_ground_truth(app_id: str, inventory: dict | None = None) -> dict:
    """Computes deterministic ground-truth verdict, missing fields, and blockers for an app."""
    inv = _get_inventory(inventory)
    if app_id not in inv:
        return {"found": False, "expected_status": None, "missing_fields": [], "blockers": []}

    app = inv[app_id]
    missing_fields = []
    blockers = []

    if _is_missing_val(app.get("runtime")):
        missing_fields.append("runtime")
    elif not any(supported in app["runtime"] for supported in CLOUD_COMPLIANT_RUNTIMES):
        blockers.append(f"Unsupported runtime: {app['runtime']}")

    if _is_missing_val(app.get("framework")):
        missing_fields.append("framework")

    deps = app.get("dependencies")
    if deps is None:
        missing_fields.append("dependencies")
    else:
        bad_deps = [p for p in deps if "legacy" in p or "activex" in p or "pycrypto" in p]
        if bad_deps:
            blockers.append(f"Blocked dependencies: {bad_deps}")

    db = app.get("database")
    if not db:
        missing_fields.append("database")
    else:
        if _is_missing_val(db.get("type")):
            missing_fields.append("database.type")
        if _is_missing_val(db.get("version")):
            missing_fields.append("database.version")
        if db.get("managed_cloud_supported") is None:
            missing_fields.append("database.managed_cloud_supported")
        elif db.get("managed_cloud_supported") is False:
            blockers.append(f"Database not managed-cloud compatible: {db.get('type')} v{db.get('version')}")

    sec = app.get("security")
    if sec is None:
        missing_fields.append("security")
    else:
        if _is_missing_val(sec.get("tls_version")):
            missing_fields.append("security.tls_version")
        elif sec.get("tls_version") in ["1.0", "1.1"]:
            blockers.append(f"Insecure TLS version: {sec.get('tls_version')}")

        if _is_missing_val(sec.get("auth_standard")):
            missing_fields.append("security.auth_standard")
        elif sec.get("auth_standard") in ["NTLM / Basic Auth", "Basic Auth"]:
            blockers.append(f"Legacy authentication: {sec.get('auth_standard')}")

        if sec.get("hardcoded_secrets") is None:
            missing_fields.append("security.hardcoded_secrets")
        elif sec.get("hardcoded_secrets") is True:
            blockers.append("Hardcoded secrets detected")

    if missing_fields:
        expected_status = "NEEDS_MORE_INFO"
    elif blockers:
        expected_status = "NOT_READY"
    else:
        expected_status = "READY_FOR_REVIEW"

    return {
        "found": True,
        "expected_status": expected_status,
        "missing_fields": missing_fields,
        "blockers": blockers,
    }
