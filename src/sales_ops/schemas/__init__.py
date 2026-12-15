"""Pydantic domain schemas for leads, CRM syncs, and HITL approvals."""

from sales_ops.schemas.approval import (
    ApprovalDecision,
    ApprovalSummary,
    AuditLogEntry,
    RunDetailResponse,
    TriggerRunResponse,
)
from sales_ops.schemas.crm import (
    CRMContactPayload,
    CRMDealPayload,
    CRMNotePayload,
    CRMSyncResult,
)
from sales_ops.schemas.lead import (
    EnrichedProfile,
    InboundLeadEvent,
    LeadSource,
    NextAction,
    QualificationCriterionScore,
    QualificationResult,
    QualificationTier,
)

__all__ = [
    "ApprovalDecision",
    "ApprovalSummary",
    "AuditLogEntry",
    "CRMContactPayload",
    "CRMDealPayload",
    "CRMNotePayload",
    "CRMSyncResult",
    "EnrichedProfile",
    "InboundLeadEvent",
    "LeadSource",
    "NextAction",
    "QualificationCriterionScore",
    "QualificationResult",
    "QualificationTier",
    "RunDetailResponse",
    "TriggerRunResponse",
]
