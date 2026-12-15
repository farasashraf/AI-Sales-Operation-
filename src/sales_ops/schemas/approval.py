"""HITL approval and API response schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from sales_ops.schemas.crm import CRMSyncResult
from sales_ops.schemas.lead import QualificationResult


class ApprovalDecision(BaseModel):
    """Human reviewer decision for a paused deal-creation approval."""

    approved: bool
    reviewer: str = Field(min_length=1)
    note: str | None = None
    override_deal_amount_usd: float | None = Field(default=None, ge=0.0)


class ApprovalSummary(BaseModel):
    """Serialized HITL approval request record."""

    approval_id: str
    tenant_id: str
    run_id: str
    status: str
    reason: str
    proposed_payload: dict[str, Any] = Field(default_factory=dict)
    reviewer: str | None = None
    review_note: str | None = None
    slack_message_ts: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class AuditLogEntry(BaseModel):
    """Serialized audit trail record."""

    id: int
    tenant_id: str
    run_id: str
    step_name: str
    action: str
    actor: str
    dry_run: bool
    input_snapshot: dict[str, Any] = Field(default_factory=dict)
    output_snapshot: dict[str, Any] = Field(default_factory=dict)
    model_reasoning: str | None = None
    status: str
    created_at: datetime


class TriggerRunResponse(BaseModel):
    """Response returned by workflow trigger and approval-resume endpoints."""

    run_id: str
    tenant_id: str
    lead_id: str
    status: str
    dry_run: bool
    idempotent_replay: bool = False
    approval_id: str | None = None
    approval_reason: str | None = None
    qualification: QualificationResult | None = None
    crm_result: CRMSyncResult | None = None
    planned_actions: list[dict[str, Any]] = Field(default_factory=list)


class RunDetailResponse(BaseModel):
    """Full run details including chronological audit trail."""

    run_id: str
    tenant_id: str
    lead_id: str
    idempotency_key: str
    status: str
    dry_run: bool
    qualification: QualificationResult | None = None
    crm_result: CRMSyncResult | None = None
    planned_actions: list[dict[str, Any]] = Field(default_factory=list)
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    audit_logs: list[AuditLogEntry] = Field(default_factory=list)
