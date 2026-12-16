import argparse
import json
from agent.agent_loop import run_readiness_agent
from agent.mock_agent import build_deterministic_walkthrough
from tools.inspection_tools import load_inventory, compute_expected_ground_truth


def run_portfolio_audit(live_mode: bool = False, output_file: str = "full_migration_report.json"):
    inventory = load_inventory()
    app_ids = sorted(list(inventory.keys()))

    print("=" * 96)
    print(f"CLOUD MIGRATION READINESS REVIEW: {len(app_ids)}-APP PORTFOLIO BATCH AUDIT")
    print(f"Execution Mode: {'LIVE OLLAMA INFERENCE' if live_mode else 'DETERMINISTIC OFFLINE SUITE'}")
    print("=" * 96)

    full_reports = []
    portfolio_summary = []

    for app_id in app_ids:
        app_meta = inventory[app_id]
        app_name = app_meta.get("name", "Unnamed Workload")
        print(f"\n[AUDITING {app_id}] {app_name}")

        mock_seq = None if live_mode else build_deterministic_walkthrough(app_id, inventory=inventory)
        summary, trace = run_readiness_agent(app_id, mock_responses=mock_seq, inventory=inventory)

        assessment = summary.get("assessment") or {}
        decision = assessment.get("status", "UNKNOWN")
        missing = assessment.get("missing_or_unknown_fields", [])
        rationale = assessment.get("rationale", "N/A")
        cost = summary.get("cost_estimate") or {}
        monthly_cost = cost.get("total_monthly_usd")
        is_min_cost = cost.get("is_minimum_estimate", False)
        cost_context_items = (
            cost.get("missing_cost_info")
            if decision == "NEEDS_MORE_INFO"
            else cost.get("extra_infra_info_needed")
            if decision == "NOT_READY"
            else []
        ) or []
        truth = compute_expected_ground_truth(app_id, inventory=inventory)
        matched_truth = (decision == truth["expected_status"])

        if monthly_cost is not None:
            cost_display = f"Min. ${monthly_cost:.2f}/mo" if is_min_cost else f"${monthly_cost:.2f}/mo"
        else:
            cost_display = "N/A"
        print(f"  Result: {decision} (Expected: {truth['expected_status']}, Gates: {len(summary['inspected_dimensions'])}/5, Steps: {len(trace)}, Est Cost: {cost_display})")
        print(f"  Missing Fields: {missing if missing else 'None'}")
        if cost_context_items:
            ctx_label = "Missing Info to Refine Cost" if decision == "NEEDS_MORE_INFO" else "Extra Infra Info for Real Cost"
            print(f"  {ctx_label}: {'; '.join(cost_context_items)}")
        print(f"  Rationale: {rationale}")

        full_reports.append({
            "app_id": app_id,
            "name": app_name,
            "owner": app_meta.get("owner", "Unassigned"),
            "summary": summary,
            "trace": trace
        })

        portfolio_summary.append({
            "id": app_id,
            "name": app_name,
            "decision": decision,
            "expected": truth["expected_status"],
            "matched": matched_truth,
            "missing_count": len(missing),
            "monthly_cost": monthly_cost,
            "is_min_cost": is_min_cost,
            "cost_context": "; ".join(cost_context_items) if cost_context_items else "Complete specs",
        })

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(full_reports, f, indent=2)

    print("\n" + "=" * 140)
    print(f"{'APP ID':<8} | {'NAME':<28} | {'DECISION':<16} | {'EST. COST/MO':<15} | {'COST CONTEXT / INFO NEEDED'}")
    print("-" * 140)
    for item in portfolio_summary:
        if item["monthly_cost"] is not None:
            prefix = "Min. " if item["is_min_cost"] else ""
            cost_str = f"{prefix}${item['monthly_cost']:,.2f}"
        else:
            cost_str = "N/A"
        ctx = item["cost_context"]
        if len(ctx) > 62:
            ctx = ctx[:59] + "..."
        print(f"{item['id']:<8} | {item['name']:<28} | {item['decision']:<16} | {cost_str:<15} | {ctx}")
    print("=" * 140)

    ready_count = sum(1 for x in portfolio_summary if x["decision"] == "READY_FOR_REVIEW")
    blocked_count = sum(1 for x in portfolio_summary if x["decision"] == "NOT_READY")
    incomplete_count = sum(1 for x in portfolio_summary if x["decision"] == "NEEDS_MORE_INFO")
    accuracy_count = sum(1 for x in portfolio_summary if x["matched"])
    total_ready_cost = sum(
        x["monthly_cost"] for x in portfolio_summary
        if x["decision"] == "READY_FOR_REVIEW" and x["monthly_cost"] is not None
    )

    print(
        f"PORTFOLIO METRICS: Total Apps: {len(app_ids)} | Ready: {ready_count} | "
        f"Blocked: {blocked_count} | Incomplete: {incomplete_count} | "
        f"Accuracy: {accuracy_count}/{len(app_ids)} | Ready Monthly Cost: ${total_ready_cost:,.2f}"
    )
    print(f"All audit traces successfully saved to '{output_file}'")
    print("=" * 96)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Full Portfolio Cloud Migration Readiness Runner")
    parser.add_argument("--live", action="store_true", help="Run against a live Ollama endpoint")
    parser.add_argument("--output", type=str, default="full_migration_report.json", help="Path to destination JSON file")
    args = parser.parse_args()

    run_portfolio_audit(live_mode=args.live, output_file=args.output)
