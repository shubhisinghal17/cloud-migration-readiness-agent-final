import json
import unittest
from fastapi.testclient import TestClient

from agent.agent_loop import run_readiness_agent
from agent.mock_agent import build_deterministic_walkthrough
from api import app
from tools.inspection_tools import (
    compute_expected_ground_truth,
    estimate_cloud_cost,
    load_inventory,
)
from tools.validator import validate_proposal


class TestMigrationExtensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = load_inventory()
        cls.client = TestClient(app)

    def test_inventory_has_20_scenarios(self):
        self.assertEqual(len(self.inventory), 20)
        for i in range(1, 21):
            self.assertIn(f"APP-{i:02d}", self.inventory)

    def test_all_20_apps_match_ground_truth_and_pass_5_gates(self):
        for app_id in sorted(self.inventory.keys()):
            mock_seq = build_deterministic_walkthrough(app_id, inventory=self.inventory)
            summary, trace = run_readiness_agent(
                app_id, mock_responses=mock_seq, inventory=self.inventory
            )
            truth = compute_expected_ground_truth(app_id, inventory=self.inventory)
            self.assertTrue(summary["finished"], f"{app_id} did not finish")
            self.assertEqual(summary["stop_reason"], "success")
            self.assertEqual(len(summary["inspected_dimensions"]), 5)
            self.assertEqual(summary["assessment"]["status"], truth["expected_status"])
            self.assertEqual(len(trace), 6)

    def test_cost_estimator_handles_all_three_categories(self):
        # READY_FOR_REVIEW -> STANDARD estimate
        app1 = estimate_cloud_cost("APP-01", inventory=self.inventory)
        self.assertEqual(app1["status"], "ESTIMATED")
        self.assertEqual(app1["cost_breakdown"]["estimate_type"], "STANDARD")
        self.assertFalse(app1["cost_breakdown"]["is_minimum_estimate"])
        self.assertEqual(app1["cost_breakdown"]["total_monthly_usd"], 405.0)
        self.assertEqual(app1["cost_breakdown"]["missing_cost_info"], [])
        self.assertEqual(app1["cost_breakdown"]["extra_infra_info_needed"], [])

        # NEEDS_MORE_INFO -> MINIMUM_ESTIMATE with missing_cost_info
        app8 = estimate_cloud_cost("APP-08", inventory=self.inventory)
        self.assertEqual(app8["status"], "MINIMUM_ESTIMATE")
        self.assertEqual(app8["cost_breakdown"]["estimate_type"], "MINIMUM_ESTIMATE")
        self.assertTrue(app8["cost_breakdown"]["is_minimum_estimate"])
        self.assertEqual(app8["cost_breakdown"]["total_monthly_usd"], 95.0)
        self.assertGreater(len(app8["cost_breakdown"]["missing_cost_info"]), 0)
        self.assertIn("could change", app8["cost_breakdown"]["cost_note"].lower())

        app9 = estimate_cloud_cost("APP-09", inventory=self.inventory)
        self.assertEqual(app9["status"], "MINIMUM_ESTIMATE")
        self.assertEqual(app9["cost_breakdown"]["total_monthly_usd"], 341.5)
        self.assertGreater(len(app9["cost_breakdown"]["missing_cost_info"]), 0)

        # NOT_READY -> MINIMUM_BASELINE with extra_infra_info_needed
        app5 = estimate_cloud_cost("APP-05", inventory=self.inventory)
        self.assertEqual(app5["status"], "MINIMUM_BASELINE")
        self.assertEqual(app5["cost_breakdown"]["estimate_type"], "MINIMUM_BASELINE")
        self.assertTrue(app5["cost_breakdown"]["is_minimum_estimate"])
        self.assertEqual(app5["cost_breakdown"]["total_monthly_usd"], 751.25)
        self.assertGreater(len(app5["cost_breakdown"]["extra_infra_info_needed"]), 0)

    def test_validator_allows_cost_and_rejects_bad_cost_type(self):
        ok, _ = validate_proposal({"action": "estimate_cloud_cost", "argument": {"app_id": "APP-01"}})
        self.assertTrue(ok)

        bad_ok, _ = validate_proposal({
            "action": "declare_assessment",
            "argument": {
                "app_id": "APP-01",
                "status": "READY_FOR_REVIEW",
                "missing_or_unknown_fields": [],
                "estimated_monthly_cost": True,
                "rationale": "Invalid boolean cost",
            },
        })
        self.assertFalse(bad_ok)

    def test_ground_truth_gate_blocks_misclassification_on_edge_cases(self):
        # APP-18 has missing security.auth_standard -> cannot be READY_FOR_REVIEW
        bad_seq = build_deterministic_walkthrough("APP-18", inventory=self.inventory)[:-1]
        bad_seq.append(json.dumps({
            "action": "declare_assessment",
            "argument": {
                "app_id": "APP-18",
                "status": "READY_FOR_REVIEW",
                "missing_or_unknown_fields": [],
                "rationale": "Incorrectly assumed ready",
            },
        }))
        summary, trace = run_readiness_agent("APP-18", mock_responses=bad_seq, inventory=self.inventory)
        self.assertFalse(summary["finished"])
        self.assertIn("FAILED", trace[-1]["check"])

        # APP-14 has Node.js 14.x EOL -> cannot be READY_FOR_REVIEW
        bad_seq_14 = build_deterministic_walkthrough("APP-14", inventory=self.inventory)[:-1]
        bad_seq_14.append(json.dumps({
            "action": "declare_assessment",
            "argument": {
                "app_id": "APP-14",
                "status": "READY_FOR_REVIEW",
                "missing_or_unknown_fields": [],
                "rationale": "Incorrectly ignored EOL runtime",
            },
        }))
        summary_14, trace_14 = run_readiness_agent("APP-14", mock_responses=bad_seq_14, inventory=self.inventory)
        self.assertFalse(summary_14["finished"])
        self.assertIn("FAILED: Blocked workload", trace_14[-1]["check"])

    def test_api_endpoints(self):
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        apps_resp = self.client.get("/api/apps")
        self.assertEqual(apps_resp.status_code, 200)
        self.assertEqual(apps_resp.json()["count"], 20)

        audit_resp = self.client.post("/api/audit/APP-01", json={"mode": "mock", "simulate_recovery": True})
        self.assertEqual(audit_resp.status_code, 200)
        body = audit_resp.json()
        self.assertEqual(body["summary"]["assessment"]["status"], "READY_FOR_REVIEW")
        self.assertEqual(len(body["trace"]), 8)

        # In-memory override: fix APP-08 missing fields -> flips to READY_FOR_REVIEW
        fixed_spec = {
            "name": "Employee Survey Portal",
            "owner": "People Operations",
            "runtime": "Node.js 18.x",
            "framework": "Express",
            "dependencies": ["express@4.19.2"],
            "database": {"type": "PostgreSQL", "version": "15.4", "managed_cloud_supported": True},
            "security": {"auth_standard": "OIDC / OAuth2", "data_classification": "Internal", "tls_version": "1.2", "hardcoded_secrets": False},
            "infrastructure": {"vcpu": 2, "memory_gb": 4, "instances": 2, "db_storage_gb": 50, "environment": "production"},
        }
        override_resp = self.client.post(
            "/api/audit/APP-08",
            json={"mode": "mock", "spec_override": fixed_spec},
        )
        self.assertEqual(override_resp.status_code, 200)
        self.assertEqual(override_resp.json()["summary"]["assessment"]["status"], "READY_FOR_REVIEW")
        self.assertIsNotNone(override_resp.json()["summary"]["cost_estimate"])

        custom_resp = self.client.post(
            "/api/audit/custom",
            json={"app_id": "CUSTOM-99", "mode": "mock", "spec": fixed_spec},
        )
        self.assertEqual(custom_resp.status_code, 200)
        self.assertEqual(custom_resp.json()["app_id"], "CUSTOM-99")

        stream_resp = self.client.get("/api/audit/APP-05/stream?mode=mock")
        self.assertEqual(stream_resp.status_code, 200)
        self.assertIn("event: step", stream_resp.text)
        self.assertIn("event: done", stream_resp.text)

        ui_resp = self.client.get("/")
        self.assertEqual(ui_resp.status_code, 200)
        self.assertIn('<div id="root"></div>', ui_resp.text)

        docs_resp = self.client.get("/docs")
        self.assertEqual(docs_resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
