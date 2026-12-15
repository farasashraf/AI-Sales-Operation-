"""CLI entrypoint for `sales-ops demo`, `sales-ops serve`, and `sales-ops mcp`."""

import argparse
import sys

import uvicorn

from sales_ops.api.app import create_app
from sales_ops.config.settings import AppSettings
from sales_ops.mcp.server import create_mcp_server
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalDecision
from sales_ops.schemas.lead import InboundLeadEvent, LeadSource


def _run_demo() -> int:
    """Run 3 deterministic local Week 1 scenarios without external API keys or Docker."""
    settings = AppSettings(
        database_url="sqlite:///:memory:",
        checkpointer_db_path=":memory:",
        adapter_mode="mock",
        llm_mode="mock",
    )
    service = WorkflowService.from_settings(settings=settings, use_memory_checkpointer=True)

    try:
        print("=== FDE AI Sales Operations Agent - Week 1 Local Demo ===\n")

        # Scenario 1: Mid-market BANT lead below $25k threshold -> auto-creates deal
        print("[Scenario 1] Mid-market BANT lead (auto-qualified, auto-deal)")
        lead_1 = InboundLeadEvent(
            email="alex.rivera@fastgrow.io",
            full_name="Alex Rivera",
            company="FastGrow Software",
            domain="fastgrow.io",
            title="VP of Revenue Operations",
            source=LeadSource.WEB_FORM,
            message=(
                "Evaluating automation tools this month to scale our CRM bottleneck; "
                "budget approved."
            ),
            estimated_deal_value_usd=18000.0,
        )
        res_1 = service.trigger_lead_workflow(
            tenant_id="acme_bant",
            lead_event=lead_1,
            idempotency_key="demo-scenario-1",
        )
        print(
            f"  status={res_1.status} | score={res_1.qualification.total_score}/100 "
            f"| contact={res_1.crm_result.contact_id} | deal={res_1.crm_result.deal_id}"
        )

        # Scenario 2: Enterprise MEDDIC lead >= $50k threshold -> HITL pause -> Approve -> Deal
        print("\n[Scenario 2] Enterprise MEDDIC lead (high-value HITL pause & Slack approval)")
        lead_2 = InboundLeadEvent(
            email="morgan.chen@megacorp.com",
            full_name="Morgan Chen",
            company="MegaCorp Enterprise",
            domain="megacorp.com",
            title="Chief Revenue Officer",
            source=LeadSource.CRM_WEBHOOK,
            message="Urgent enterprise RFP for Q1 deployment; budget approved for 500 seats.",
            estimated_deal_value_usd=85000.0,
        )
        res_2_paused = service.trigger_lead_workflow(
            tenant_id="enterprise_meddic",
            lead_event=lead_2,
            idempotency_key="demo-scenario-2",
        )
        print(
            f"  paused status={res_2_paused.status} | approval_id={res_2_paused.approval_id}"
        )
        print(f"  reason: {res_2_paused.approval_reason}")

        res_2_done = service.resume_approval(
            tenant_id="enterprise_meddic",
            approval_id=res_2_paused.approval_id,
            decision=ApprovalDecision(
                approved=True,
                reviewer="vp-sales-ops",
                note="Approved via demo Slack review",
            ),
        )
        print(
            f"  resumed status={res_2_done.status} | contact={res_2_done.crm_result.contact_id} "
            f"| deal={res_2_done.crm_result.deal_id}"
        )

        # Scenario 3: Dry-run mode -> zero external writes, planned actions recorded
        print("\n[Scenario 3] Dry-run mode (zero CRM/Slack writes)")
        res_3 = service.trigger_lead_workflow(
            tenant_id="acme_bant",
            lead_event=lead_1,
            idempotency_key="demo-scenario-3-dry",
            dry_run_override=True,
        )
        print(
            f"  status={res_3.status} | dry_run={res_3.dry_run} "
            f"| planned_actions={len(res_3.planned_actions)}"
        )

        detail = service.get_run_detail(
            tenant_id="enterprise_meddic", run_id=res_2_done.run_id
        )
        print(f"\n[Audit Trail for Enterprise Run {detail.run_id}]")
        for entry in detail.audit_logs:
            print(
                f"  - step={entry.step_name:<22} action={entry.action:<26} "
                f"status={entry.status} dry_run={entry.dry_run}"
            )
    finally:
        service.close()

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sales-ops", description="FDE AI Sales Operations Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="Run offline Week 1 scenarios with mock adapters.")

    serve_parser = sub.add_parser("serve", help="Start the FastAPI webhook & inspection server.")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)

    sub.add_parser("mcp", help="Start the MCPServer over stdio.")

    args = parser.parse_args(argv)
    if args.command == "demo":
        return _run_demo()
    if args.command == "serve":
        app = create_app()
        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.command == "mcp":
        service = WorkflowService.from_settings()
        try:
            mcp = create_mcp_server(service)
            mcp.run(transport="stdio")
        finally:
            service.close()
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
