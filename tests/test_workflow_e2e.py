"""End-to-end LangGraph workflow tests: auto-deal, HITL pause/resume, dry-run, and replay."""

import pytest

from sales_ops.guardrails.kill_switch import KillSwitchActiveError
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalDecision
from sales_ops.schemas.lead import InboundLeadEvent, LeadSource


def test_auto_qualified_mid_market_lead_creates_deal_without_pause(
    workflow_service: WorkflowService,
):
    lead = InboundLeadEvent(
        email="alex.rivera@fastgrow.io",
        full_name="Alex Rivera",
        company="FastGrow Software",
        domain="fastgrow.io",
        title="VP of Revenue Operations",
        source=LeadSource.WEB_FORM,
        message="Evaluating automation tools this month to fix CRM bottleneck; budget approved.",
        estimated_deal_value_usd=18000.0,
    )
    res = workflow_service.trigger_lead_workflow(
        tenant_id="acme_bant",
        lead_event=lead,
        idempotency_key="e2e-auto-1",
    )

    assert res.status == "completed"
    assert res.approval_id is None
    assert res.qualification is not None
    assert res.qualification.total_score >= 65
    assert res.crm_result is not None
    assert res.crm_result.contact_id is not None
    assert res.crm_result.note_id is not None
    assert res.crm_result.deal_id is not None

    crm = workflow_service.adapter_registry.mock_crm
    assert len(crm.contacts["acme_bant"]) == 1
    assert len(crm.notes["acme_bant"]) == 1
    assert len(crm.deals["acme_bant"]) == 1
    assert len(workflow_service.adapter_registry.mock_comms.summary_messages) == 1


def test_high_value_lead_pauses_for_hitl_then_creates_deal_on_approve(
    workflow_service: WorkflowService,
):
    lead = InboundLeadEvent(
        email="morgan.chen@megacorp.com",
        full_name="Morgan Chen",
        company="MegaCorp Enterprise",
        domain="megacorp.com",
        title="Chief Revenue Officer",
        source=LeadSource.CRM_WEBHOOK,
        message="Urgent enterprise RFP for Q1 deployment; budget approved.",
        estimated_deal_value_usd=85000.0,
    )
    paused = workflow_service.trigger_lead_workflow(
        tenant_id="enterprise_meddic",
        lead_event=lead,
        idempotency_key="e2e-hitl-approve",
    )

    assert paused.status == "awaiting_approval"
    assert paused.approval_id is not None

    crm = workflow_service.adapter_registry.mock_crm
    comms = workflow_service.adapter_registry.mock_comms
    # Low-risk Contact & Note already synced, Deal NOT created yet
    assert len(crm.contacts["enterprise_meddic"]) == 1
    assert len(crm.notes["enterprise_meddic"]) == 1
    assert len(crm.deals["enterprise_meddic"]) == 0
    assert len(comms.approval_messages) == 1

    resumed = workflow_service.resume_approval(
        tenant_id="enterprise_meddic",
        approval_id=paused.approval_id,
        decision=ApprovalDecision(
            approved=True,
            reviewer="sarah.vp",
            note="Looks solid",
            override_deal_amount_usd=90000.0,
        ),
    )

    assert resumed.status == "completed"
    assert resumed.crm_result is not None
    assert resumed.crm_result.deal_id is not None
    assert len(crm.deals["enterprise_meddic"]) == 1
    assert crm.deals["enterprise_meddic"][0]["properties"]["amount"] == "90000.0"
    # Approval card must NOT be sent twice when LangGraph replays the interrupted node
    assert len(comms.approval_messages) == 1
    assert len(comms.summary_messages) == 1

    detail = workflow_service.get_run_detail(
        tenant_id="enterprise_meddic", run_id=resumed.run_id
    )
    steps = [a.step_name for a in detail.audit_logs]
    assert steps == [
        "enrich",
        "qualify",
        "sync_contact_and_note",
        "request_deal_approval",
        "create_deal",
        "notify_slack_summary",
    ]


def test_low_confidence_lead_pauses_and_skips_deal_when_rejected(
    workflow_service: WorkflowService,
):
    lead = InboundLeadEvent(
        email="pat@unknownstartup.io",
        full_name="Pat Lee",
        company="Unknown Startup",
        domain="unknownstartup.io",
        title="VP Operations",
        source=LeadSource.INBOUND_EMAIL,
        message="Looking to automate workflows; timeline TBD and scope unclear right now.",
        estimated_deal_value_usd=12000.0,
    )
    paused = workflow_service.trigger_lead_workflow(
        tenant_id="acme_bant",
        lead_event=lead,
        idempotency_key="e2e-hitl-reject",
    )
    assert paused.status == "awaiting_approval"
    assert paused.approval_id is not None

    rejected = workflow_service.resume_approval(
        tenant_id="acme_bant",
        approval_id=paused.approval_id,
        decision=ApprovalDecision(approved=False, reviewer="ops-lead", note="Too early"),
    )
    assert rejected.status == "rejected"
    assert len(workflow_service.adapter_registry.mock_crm.deals["acme_bant"]) == 0


def test_unqualified_lead_syncs_contact_only_no_deal_or_approval(
    workflow_service: WorkflowService,
):
    lead = InboundLeadEvent(
        email="student@tinybakery.local",
        full_name="Sam Baker",
        company="Tiny Bakery",
        domain="tinybakery.local",
        title="Intern",
        source=LeadSource.WEB_FORM,
        message="I am a student just browsing free tier tools for homework.",
    )
    res = workflow_service.trigger_lead_workflow(
        tenant_id="acme_bant",
        lead_event=lead,
        idempotency_key="e2e-unqualified",
    )
    assert res.status == "completed"
    assert res.approval_id is None
    assert len(workflow_service.adapter_registry.mock_crm.contacts["acme_bant"]) == 1
    assert len(workflow_service.adapter_registry.mock_crm.deals["acme_bant"]) == 0


def test_duplicate_idempotency_key_returns_existing_run_without_duplicate_writes(
    workflow_service: WorkflowService,
):
    lead = InboundLeadEvent(
        email="alex.rivera@fastgrow.io",
        full_name="Alex Rivera",
        company="FastGrow Software",
        domain="fastgrow.io",
        title="VP of Revenue Operations",
        source=LeadSource.WEB_FORM,
        message="Evaluating automation tools this month; budget approved.",
        estimated_deal_value_usd=15000.0,
    )
    first = workflow_service.trigger_lead_workflow(
        tenant_id="acme_bant", lead_event=lead, idempotency_key="dup-key-1"
    )
    second = workflow_service.trigger_lead_workflow(
        tenant_id="acme_bant", lead_event=lead, idempotency_key="dup-key-1"
    )

    assert first.idempotent_replay is False
    assert second.idempotent_replay is True
    assert second.run_id == first.run_id
    assert len(workflow_service.adapter_registry.mock_crm.deals["acme_bant"]) == 1


def test_dry_run_mode_performs_zero_external_mutations(workflow_service: WorkflowService):
    lead = InboundLeadEvent(
        email="morgan.chen@megacorp.com",
        full_name="Morgan Chen",
        company="MegaCorp Enterprise",
        domain="megacorp.com",
        title="Chief Revenue Officer",
        source=LeadSource.WEB_FORM,
        message="Urgent enterprise deployment; budget approved.",
        estimated_deal_value_usd=95000.0,
    )
    res = workflow_service.trigger_lead_workflow(
        tenant_id="enterprise_meddic",
        lead_event=lead,
        idempotency_key="dry-run-1",
        dry_run_override=True,
    )
    assert res.status == "dry_run"
    assert res.dry_run is True
    assert len(res.planned_actions) >= 3
    assert len(workflow_service.adapter_registry.mock_crm.contacts["enterprise_meddic"]) == 0
    assert len(workflow_service.adapter_registry.mock_crm.deals["enterprise_meddic"]) == 0
    assert len(workflow_service.adapter_registry.mock_comms.approval_messages) == 0
    assert len(workflow_service.adapter_registry.mock_comms.summary_messages) == 0


def test_kill_switch_blocks_resume_after_pause(workflow_service: WorkflowService):
    lead = InboundLeadEvent(
        email="morgan.chen@megacorp.com",
        full_name="Morgan Chen",
        company="MegaCorp Enterprise",
        domain="megacorp.com",
        title="Chief Revenue Officer",
        source=LeadSource.CRM_WEBHOOK,
        message="Urgent enterprise RFP; budget approved.",
        estimated_deal_value_usd=85000.0,
    )
    paused = workflow_service.trigger_lead_workflow(
        tenant_id="enterprise_meddic",
        lead_event=lead,
        idempotency_key="kill-resume-1",
    )
    workflow_service.settings.global_kill_switch = True
    with pytest.raises(KillSwitchActiveError):
        workflow_service.resume_approval(
            tenant_id="enterprise_meddic",
            approval_id=paused.approval_id,
            decision=ApprovalDecision(approved=True, reviewer="admin"),
        )
