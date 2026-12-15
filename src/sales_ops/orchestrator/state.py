"""LangGraph workflow state definition."""

from typing import Any, TypedDict


class SalesOpsState(TypedDict, total=False):
    """Deterministic state shared across LangGraph nodes."""

    tenant_id: str
    run_id: str
    lead_id: str
    dry_run: bool

    lead_event: dict[str, Any]
    enriched_profile: dict[str, Any]
    qualification: dict[str, Any]
    contact_sync: dict[str, Any]

    needs_approval: bool
    approval_reason: str | None
    approval_id: str | None
    approval_decision: dict[str, Any] | None

    deal_sync: dict[str, Any] | None
    planned_actions: list[dict[str, Any]]
    slack_summary_ts: str | None
    final_status: str
