"""Qualification skill: evaluates lead against tenant's BANT or MEDDIC rubric."""

import json

from sales_ops.config.tenant import TenantConfig
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.llm.observability import TraceContext
from sales_ops.llm.protocol import LLMClient
from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent, QualificationResult


def build_qualification_prompts(
    *,
    tenant: TenantConfig,
    lead: InboundLeadEvent,
    enriched: EnrichedProfile,
) -> tuple[str, str]:
    """Construct deterministic system & user prompts containing rubric and context JSON."""
    system_prompt = (
        "You are a disciplined B2B Sales Operations qualification analyst. "
        f"Score the inbound lead strictly using the {tenant.rubric.framework.upper()} rubric "
        f"for tenant '{tenant.display_name}'. "
        "Provide integer criterion scores bounded by each criterion's weight, "
        "a total_score equal to their sum (0-100), a calibrated confidence (0.0-1.0), "
        "concise reasons and risks, and a deterministic next_action."
    )

    context_payload = {
        "tenant_id": tenant.tenant_id,
        "rubric": tenant.rubric.model_dump(mode="json"),
        "lead": {
            "full_name": lead.full_name,
            "company": lead.company,
            "domain": lead.domain,
            "title": lead.title,
            "source": lead.source.value,
            "message": lead.message,
            "estimated_deal_value_usd": lead.estimated_deal_value_usd,
        },
        "enriched": enriched.model_dump(mode="json"),
    }

    user_prompt = (
        "Evaluate the following lead and enriched company profile against the rubric.\n\n"
        f"```json\n{json.dumps(context_payload, indent=2)}\n```"
    )
    return system_prompt, user_prompt


def run_qualify_skill(
    *,
    tenant: TenantConfig,
    run_id: str,
    lead: InboundLeadEvent,
    enriched: EnrichedProfile,
    llm_client: LLMClient,
    repo: SalesOpsRepository,
    dry_run: bool = False,
) -> QualificationResult:
    """Score a lead with the LLM client and record structured qualification reasoning."""
    system_prompt, user_prompt = build_qualification_prompts(
        tenant=tenant, lead=lead, enriched=enriched
    )
    result = llm_client.generate_structured(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        response_model=QualificationResult,
        trace=TraceContext(tenant_id=tenant.tenant_id, run_id=run_id, step_name="qualify"),
    )

    redact = tenant.guardrails.redact_pii_in_audit
    repo.update_run(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        qualification_score=result.total_score,
        qualification_tier=result.tier.value,
        qualification_confidence=result.confidence,
        next_action=result.next_action.value,
        qualification_json=result.model_dump(mode="json"),
    )
    repo.append_audit_log(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        step_name="qualify",
        action=f"qualify_{tenant.rubric.framework}",
        dry_run=dry_run,
        input_snapshot=sanitize_pii(
            {"company": lead.company, "industry": enriched.industry},
            enabled=redact,
        ),
        output_snapshot=sanitize_pii(result.model_dump(mode="json"), enabled=redact),
        model_reasoning=result.recommended_owner_note,
        status="ok",
    )
    return result
