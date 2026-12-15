"""Tests for multi-tenant YAML configs, credential isolation, and DB tenant scoping."""

from pathlib import Path

import pytest

from sales_ops.config.credentials import EnvTenantCredentialProvider
from sales_ops.config.tenant import TenantConfigRegistry, TenantNotFoundError
from sales_ops.db.repository import RecordNotFoundError
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalDecision
from sales_ops.schemas.lead import InboundLeadEvent, LeadSource

TENANT_DIR = Path(__file__).resolve().parent.parent / "configs" / "tenants"


def test_tenant_configs_load_and_validate_bant_and_meddic():
    registry = TenantConfigRegistry(TENANT_DIR)
    assert set(registry.list_tenant_ids()) >= {"acme_bant", "enterprise_meddic"}

    acme = registry.get("acme_bant")
    assert acme.rubric.framework == "bant"
    assert sum(c.weight for c in acme.rubric.criteria) == 100
    assert acme.hitl.require_approval_for_deals_above_usd == 25000

    ent = registry.get("enterprise_meddic")
    assert ent.rubric.framework == "meddic"
    assert ent.crm_field_allowlist.strict_mode is True

    with pytest.raises(TenantNotFoundError):
        registry.get("nonexistent_client")


def test_isolated_credential_provider_never_crosses_tenants():
    creds = EnvTenantCredentialProvider(
        env={
            "TENANT_ACME_BANT_HUBSPOT_TOKEN": "hs-acme-secret",
            "TENANT_ENTERPRISE_MEDDIC_HUBSPOT_TOKEN": "hs-ent-secret",
            "HUBSPOT_TOKEN": "global-fallback",
        },
        allow_fallback=False,
    )
    assert creds.get_secret("acme_bant", "HUBSPOT_TOKEN") == "hs-acme-secret"
    assert creds.get_secret("enterprise_meddic", "HUBSPOT_TOKEN") == "hs-ent-secret"
    assert creds.get_secret("other_tenant", "HUBSPOT_TOKEN") is None


def test_cross_tenant_db_isolation(workflow_service: WorkflowService):
    lead = InboundLeadEvent(
        email="morgan.chen@megacorp.com",
        full_name="Morgan Chen",
        company="MegaCorp Enterprise",
        domain="megacorp.com",
        title="Chief Revenue Officer",
        source=LeadSource.CRM_WEBHOOK,
        message="Urgent enterprise RFP for Q1 deployment; budget approved.",
        estimated_deal_value_usd=90000.0,
    )
    paused = workflow_service.trigger_lead_workflow(
        tenant_id="enterprise_meddic",
        lead_event=lead,
        idempotency_key="iso-test-1",
    )
    assert paused.status == "awaiting_approval"
    assert paused.approval_id is not None

    # Tenant A cannot inspect or approve Tenant B's run/approval
    with pytest.raises(RecordNotFoundError):
        workflow_service.get_run_detail(tenant_id="acme_bant", run_id=paused.run_id)

    with pytest.raises(RecordNotFoundError):
        workflow_service.resume_approval(
            tenant_id="acme_bant",
            approval_id=paused.approval_id,
            decision=ApprovalDecision(approved=True, reviewer="attacker"),
        )
