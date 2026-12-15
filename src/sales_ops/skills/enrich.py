"""Enrichment skill: pulls company and contact firmographic data."""

from sales_ops.adapters.protocols import EnrichmentAdapter
from sales_ops.config.tenant import TenantConfig
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent


def run_enrich_skill(
    *,
    tenant: TenantConfig,
    run_id: str,
    lead_id: str,
    lead: InboundLeadEvent,
    enrichment_adapter: EnrichmentAdapter,
    repo: SalesOpsRepository,
    dry_run: bool = False,
) -> EnrichedProfile:
    """Execute enrichment adapter, update lead record, and append audit log."""
    profile = enrichment_adapter.enrich_lead(lead)
    redact = tenant.guardrails.redact_pii_in_audit

    repo.update_lead_enrichment(
        tenant_id=tenant.tenant_id,
        lead_id=lead_id,
        enrichment=profile.model_dump(mode="json"),
        status="enriched",
    )
    repo.append_audit_log(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        step_name="enrich",
        action="enrich_lead",
        dry_run=dry_run,
        input_snapshot=sanitize_pii(
            {"email": lead.email, "company": lead.company, "domain": lead.domain},
            enabled=redact,
        ),
        output_snapshot=sanitize_pii(profile.model_dump(mode="json"), enabled=redact),
        status="ok",
    )
    return profile
