"""Lead intake, enrichment, and qualification schemas."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class LeadSource(StrEnum):
    WEB_FORM = "web_form"
    INBOUND_EMAIL = "inbound_email"
    CRM_WEBHOOK = "crm_webhook"
    MANUAL = "manual"


class InboundLeadEvent(BaseModel):
    """Canonical inbound lead payload from forms, emails, or CRM webhooks."""

    email: str = Field(min_length=3)
    full_name: str = Field(min_length=1)
    company: str = Field(min_length=1)
    domain: str | None = None
    title: str | None = None
    phone: str | None = None
    source: LeadSource = LeadSource.WEB_FORM
    message: str = ""
    estimated_deal_value_usd: float | None = Field(default=None, ge=0.0)
    external_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EnrichedProfile(BaseModel):
    """Structured firmographic and contact profile produced by enrichment."""

    company_name: str
    domain: str
    industry: str = "Unknown"
    employee_count: int = Field(default=0, ge=0)
    annual_revenue_usd: float | None = Field(default=None, ge=0.0)
    role_title: str = "Unknown"
    seniority: str = "Unknown"
    location: str = "Unknown"
    tech_stack: list[str] = Field(default_factory=list)
    summary: str = ""
    sources: list[str] = Field(default_factory=list)


class QualificationTier(StrEnum):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"
    DISQUALIFIED = "disqualified"


class NextAction(StrEnum):
    CREATE_DEAL = "create_deal"
    NURTURE = "nurture"
    DISQUALIFY = "disqualify"
    HUMAN_REVIEW = "human_review"


class QualificationCriterionScore(BaseModel):
    """Score and rationale for a single rubric dimension."""

    criterion: str
    score: int = Field(ge=0)
    max_score: int = Field(ge=1)
    rationale: str


class QualificationResult(BaseModel):
    """Schema-validated LLM qualification decision."""

    framework: Literal["bant", "meddic"]
    total_score: int = Field(ge=0, le=100)
    tier: QualificationTier
    confidence: float = Field(ge=0.0, le=1.0)
    estimated_deal_value_usd: float | None = Field(default=None, ge=0.0)
    criterion_scores: list[QualificationCriterionScore] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    next_action: NextAction
    recommended_owner_note: str
