import json
from tools.inspection_tools import (
    compute_expected_ground_truth,
    estimate_cloud_cost,
)


def build_deterministic_walkthrough(app_id: str, inventory: dict | None = None) -> list[str]:
    """
    Generates a deterministic 6-step mock response sequence for any application ID
    using ground-truth tool outputs so offline evaluation and UI demos work for
    both portfolio apps and user-submitted custom workloads.
    """
    truth = compute_expected_ground_truth(app_id, inventory=inventory)
    cost_res = estimate_cloud_cost(app_id, inventory=inventory)
    breakdown = cost_res.get("cost_breakdown")
    monthly_cost = breakdown["total_monthly_usd"] if breakdown else None

    status = truth.get("expected_status") or "NEEDS_MORE_INFO"
    missing = truth.get("missing_fields", [])
    blockers = truth.get("blockers", [])

    if status == "NEEDS_MORE_INFO":
        rationale = f"Missing or unknown metadata: {', '.join(missing)}."
        if blockers:
            rationale += f" Detected blockers also require attention: {', '.join(blockers)}."
        if monthly_cost is not None:
            rationale += f" Minimum estimated cost: ${monthly_cost:.2f}/mo (could change once missing data is provided)."
    elif status == "NOT_READY":
        rationale = f"Blocked by compliance/compatibility issues: {', '.join(blockers)}."
        if monthly_cost is not None:
            rationale += f" Minimum baseline cost: ${monthly_cost:.2f}/mo (additional infrastructure details needed for real cost)."
    else:
        rationale = "All technical dimensions meet cloud compliance baselines."
        if monthly_cost is not None:
            rationale += f" Estimated cloud run cost: ${monthly_cost:.2f}/mo."

    return [
        json.dumps({"action": "inspect_app_overview", "argument": {"app_id": app_id}}),
        json.dumps({"action": "inspect_dependencies", "argument": {"app_id": app_id}}),
        json.dumps({"action": "inspect_database", "argument": {"app_id": app_id}}),
        json.dumps({"action": "inspect_security", "argument": {"app_id": app_id}}),
        json.dumps({"action": "estimate_cloud_cost", "argument": {"app_id": app_id}}),
        json.dumps({
            "action": "declare_assessment",
            "argument": {
                "app_id": app_id,
                "status": status,
                "missing_or_unknown_fields": missing,
                "estimated_monthly_cost": monthly_cost,
                "rationale": rationale,
            },
        }),
    ]
