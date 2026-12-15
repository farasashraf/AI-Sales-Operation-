"""CRM Sync skill: guarded low-risk Contact/Note sync and gated Deal creation."""

from datetime import UTC, datetime
from typing import Any

from sales_ops.adapters.protocols import CRMAdapter
from sales_ops.config.settings import AppSettings
from sales_ops.config.tenant import TenantConfig
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.allowlist import enforce_field_allowlist
from sales_ops.guardrails.idempotency import StepIdempotencyGuard
from sales_ops.guardrails.kill_switch import assert_not_killed
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.schemas.crm import CRMSyncResult
from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent, QualificationResult


def _split_name(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split(None, 1)
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def run_sync_contact_and_note_skill(
    *,
    settings: AppSettings,
    tenant: TenantConfig,
    run_id: str,
    lead: InboundLeadEvent,
    enriched: EnrichedProfile,
    qualification: QualificationResult,
    crm_adapter: CRMAdapter,
    repo: SalesOpsRepository,
    dry_run: bool,
) -> tuple[CRMSyncResult, list[dict[str, Any]]]:
    """Upsert CRM Contact and attach Qualification Note (auto-run low-risk step)."""
    assert_not_killed(settings, tenant)
    redact = tenant.guardrails.redact_pii_in_audit
    first_name, last_name = _split_name(lead.full_name)

    raw_contact_props: dict[str, Any] = {
        "email": lead.email,
        "firstname": first_name,
        "lastname": last_name,
        "company": enriched.company_name,
        "jobtitle": enriched.role_title,
        "phone": lead.phone,
        "industry": enriched.industry,
        "lifecyclestage": (
            "salesqualifiedlead"
            if qualification.total_score >= tenant.rubric.min_qualify_score
            else "lead"
        ),
        "hs_lead_status": qualification.tier.value.upper(),
    }
    # Drop None values before allowlist check so optional missing phone doesn't trigger strict mode
    raw_contact_props = {k: v for k, v in raw_contact_props.items() if v is not None and v != ""}

    allowed_contact, dropped_contact = enforce_field_allowlist(
        raw_contact_props,
        tenant.crm_field_allowlist.contact,
        strict_mode=tenant.crm_field_allowlist.strict_mode,
    )

    note_body = (
        f"AI Sales Ops Qualification ({qualification.framework.upper()})\n"
        f"Score: {qualification.total_score}/100 | Tier: {qualification.tier.value} | "
        f"Confidence: {qualification.confidence:.0%}\n"
        f"Next Action: {qualification.next_action.value}\n"
        f"Reasons: {'; '.join(qualification.reasons)}\n"
        f"Note: {qualification.recommended_owner_note}"
    )
    raw_note_props: dict[str, Any] = {
        "hs_note_body": note_body,
        "hs_timestamp": datetime.now(UTC).isoformat(),
    }
    allowed_note, dropped_note = enforce_field_allowlist(
        raw_note_props,
        tenant.crm_field_allowlist.note,
        strict_mode=tenant.crm_field_allowlist.strict_mode,
    )

    dropped_all = [*dropped_contact, *dropped_note]
    planned_actions: list[dict[str, Any]] = []

    if dry_run:
        planned_actions.append(
            {
                "step": "sync_contact_and_note",
                "action": "upsert_contact",
                "properties": sanitize_pii(allowed_contact, enabled=redact),
                "dropped_fields": dropped_contact,
            }
        )
        planned_actions.append(
            {
                "step": "sync_contact_and_note",
                "action": "create_note",
                "properties": sanitize_pii(allowed_note, enabled=redact),
                "dropped_fields": dropped_note,
            }
        )
        result = CRMSyncResult(
            contact_id="dry_run_contact",
            note_id="dry_run_note",
            contact_action="dry_run",
            dropped_fields=dropped_all,
            dry_run=True,
        )
        repo.append_audit_log(
            tenant_id=tenant.tenant_id,
            run_id=run_id,
            step_name="sync_contact_and_note",
            action="crm_contact_note_dry_run",
            dry_run=True,
            input_snapshot=sanitize_pii(allowed_contact, enabled=redact),
            output_snapshot=result.model_dump(mode="json"),
            status="dry_run",
        )
        return result, planned_actions

    guard = StepIdempotencyGuard(repo)
    contact_res, contact_hit = guard.execute_once(
        tenant_id=tenant.tenant_id,
        step_key=f"crm_contact:{tenant.tenant_id}:{lead.email.lower()}",
        fn=lambda: crm_adapter.upsert_contact(
            tenant_id=tenant.tenant_id,
            email=lead.email,
            properties=allowed_contact,
        ),
    )
    contact_id = str(contact_res["contact_id"])

    note_res, note_hit = guard.execute_once(
        tenant_id=tenant.tenant_id,
        step_key=f"crm_note:{run_id}",
        fn=lambda: crm_adapter.create_note(
            tenant_id=tenant.tenant_id,
            contact_id=contact_id,
            deal_id=None,
            properties=allowed_note,
        ),
    )

    result = CRMSyncResult(
        contact_id=contact_id,
        note_id=str(note_res["note_id"]),
        contact_action=str(contact_res.get("action", "upserted")),
        dropped_fields=dropped_all,
        dry_run=False,
        idempotent_hit=contact_hit and note_hit,
    )
    repo.update_run(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        crm_result_json=result.model_dump(mode="json"),
    )
    repo.append_audit_log(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        step_name="sync_contact_and_note",
        action="crm_contact_note_sync",
        dry_run=False,
        input_snapshot=sanitize_pii(
            {"email": lead.email, "dropped_fields": dropped_all}, enabled=redact
        ),
        output_snapshot=result.model_dump(mode="json"),
        status="ok",
    )
    return result, planned_actions


def run_create_deal_skill(
    *,
    settings: AppSettings,
    tenant: TenantConfig,
    run_id: str,
    lead: InboundLeadEvent,
    enriched: EnrichedProfile,
    qualification: QualificationResult,
    prior_sync: CRMSyncResult,
    crm_adapter: CRMAdapter,
    repo: SalesOpsRepository,
    dry_run: bool,
    override_amount_usd: float | None = None,
) -> tuple[CRMSyncResult, list[dict[str, Any]]]:
    """Create a HubSpot deal after qualification (and HITL approval when required)."""
    assert_not_killed(settings, tenant)
    redact = tenant.guardrails.redact_pii_in_audit

    deal_amount = (
        override_amount_usd
        if override_amount_usd is not None
        else (qualification.estimated_deal_value_usd or lead.estimated_deal_value_usd or 0.0)
    )
    raw_deal_props: dict[str, Any] = {
        "dealname": f"{enriched.company_name} - {qualification.framework.upper()} Inbound",
        "amount": str(round(float(deal_amount), 2)),
        "dealstage": "qualifiedtobuy",
        "pipeline": "default",
        "qualification_score": qualification.total_score,
        "qualification_framework": qualification.framework,
    }

    allowed_deal, dropped_deal = enforce_field_allowlist(
        raw_deal_props,
        tenant.crm_field_allowlist.deal,
        strict_mode=tenant.crm_field_allowlist.strict_mode,
    )

    if dry_run:
        planned = [
            {
                "step": "create_deal",
                "action": "create_deal",
                "properties": allowed_deal,
                "dropped_fields": dropped_deal,
            }
        ]
        updated = prior_sync.model_copy(
            update={
                "deal_id": "dry_run_deal",
                "deal_action": "dry_run",
                "dropped_fields": [*prior_sync.dropped_fields, *dropped_deal],
                "dry_run": True,
            }
        )
        repo.append_audit_log(
            tenant_id=tenant.tenant_id,
            run_id=run_id,
            step_name="create_deal",
            action="crm_deal_dry_run",
            dry_run=True,
            input_snapshot=allowed_deal,
            output_snapshot=updated.model_dump(mode="json"),
            status="dry_run",
        )
        return updated, planned

    guard = StepIdempotencyGuard(repo)
    deal_res, deal_hit = guard.execute_once(
        tenant_id=tenant.tenant_id,
        step_key=f"crm_deal:{run_id}",
        fn=lambda: crm_adapter.create_deal(
            tenant_id=tenant.tenant_id,
            contact_id=prior_sync.contact_id,
            properties=allowed_deal,
        ),
    )

    updated = prior_sync.model_copy(
        update={
            "deal_id": str(deal_res["deal_id"]),
            "deal_action": str(deal_res.get("action", "created")),
            "dropped_fields": [*prior_sync.dropped_fields, *dropped_deal],
            "idempotent_hit": prior_sync.idempotent_hit or deal_hit,
        }
    )
    repo.update_run(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        crm_result_json=updated.model_dump(mode="json"),
    )
    repo.append_audit_log(
        tenant_id=tenant.tenant_id,
        run_id=run_id,
        step_name="create_deal",
        action="crm_deal_create",
        dry_run=False,
        input_snapshot=sanitize_pii(allowed_deal, enabled=redact),
        output_snapshot=updated.model_dump(mode="json"),
        status="ok",
    )
    return updated, []
