"""Thin MCPServer wrapper exposing guarded tenant-scoped sales-ops tools."""

from typing import Any

from mcp.server.mcpserver import MCPServer

from sales_ops.llm.observability import TraceContext
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalDecision
from sales_ops.schemas.lead import (
    EnrichedProfile,
    InboundLeadEvent,
    LeadSource,
    QualificationResult,
)
from sales_ops.skills.qualify import build_qualification_prompts


def create_mcp_server(service: WorkflowService) -> MCPServer:
    """Create an MCPServer exposing reusable, guardrail-enforced sales-ops tools."""
    mcp = MCPServer("sales-ops-tools")

    @mcp.tool(description="Enrich a lead's company and contact profile using the tenant's adapter.")
    def enrich_lead(
        tenant_id: str,
        email: str,
        full_name: str,
        company: str,
        domain: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        service.tenant_registry.get(tenant_id)
        lead = InboundLeadEvent(
            email=email,
            full_name=full_name,
            company=company,
            domain=domain,
            title=title,
            source=LeadSource.MANUAL,
        )
        profile = service.adapter_registry.get_enrichment(tenant_id).enrich_lead(lead)
        return profile.model_dump(mode="json")

    @mcp.tool(description="Score an enriched lead against a tenant's BANT or MEDDIC rubric.")
    def qualify_lead(
        tenant_id: str,
        lead_payload: dict[str, Any],
        enriched_payload: dict[str, Any],
    ) -> dict[str, Any]:
        tenant = service.tenant_registry.get(tenant_id)
        lead = InboundLeadEvent.model_validate(lead_payload)
        enriched = EnrichedProfile.model_validate(enriched_payload)
        system_prompt, user_prompt = build_qualification_prompts(
            tenant=tenant, lead=lead, enriched=enriched
        )
        result = service.adapter_registry.get_llm(tenant_id).generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=QualificationResult,
            trace=TraceContext(tenant_id=tenant_id, run_id="mcp-ad-hoc", step_name="qualify"),
        )
        return result.model_dump(mode="json")

    @mcp.tool(
        description=(
            "Trigger the full guarded Week 1 workflow (enrich, qualify, HubSpot sync, HITL gate)."
        )
    )
    def trigger_lead_qualification(
        tenant_id: str,
        email: str,
        full_name: str,
        company: str,
        idempotency_key: str,
        domain: str | None = None,
        title: str | None = None,
        message: str = "",
        estimated_deal_value_usd: float | None = None,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        lead = InboundLeadEvent(
            email=email,
            full_name=full_name,
            company=company,
            domain=domain,
            title=title,
            message=message,
            estimated_deal_value_usd=estimated_deal_value_usd,
            source=LeadSource.MANUAL,
        )
        response = service.trigger_lead_workflow(
            tenant_id=tenant_id,
            lead_event=lead,
            idempotency_key=idempotency_key,
            dry_run_override=dry_run,
        )
        return response.model_dump(mode="json")

    @mcp.tool(description="Approve or reject a paused HITL deal creation request.")
    def resolve_deal_approval(
        tenant_id: str,
        approval_id: str,
        approved: bool,
        reviewer: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        response = service.resume_approval(
            tenant_id=tenant_id,
            approval_id=approval_id,
            decision=ApprovalDecision(approved=approved, reviewer=reviewer, note=note),
        )
        return response.model_dump(mode="json")

    @mcp.tool(description="Fetch run status, qualification output, CRM sync, and audit logs.")
    def get_run_audit_trail(tenant_id: str, run_id: str) -> dict[str, Any]:
        detail = service.get_run_detail(tenant_id=tenant_id, run_id=run_id)
        return detail.model_dump(mode="json")

    return mcp
