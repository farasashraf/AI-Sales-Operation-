"""CRM write payload and result schemas."""

from typing import Any

from pydantic import BaseModel, Field


class CRMContactPayload(BaseModel):
    """Contact fields destined for HubSpot upsert."""

    email: str
    properties: dict[str, Any] = Field(default_factory=dict)


class CRMNotePayload(BaseModel):
    """Qualification note payload for HubSpot."""

    contact_id: str | None = None
    deal_id: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class CRMDealPayload(BaseModel):
    """Deal payload destined for HubSpot deal creation."""

    contact_id: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class CRMSyncResult(BaseModel):
    """Outcome of a CRM contact/note/deal sync step."""

    contact_id: str | None = None
    note_id: str | None = None
    deal_id: str | None = None
    contact_action: str | None = None
    deal_action: str | None = None
    dropped_fields: list[str] = Field(default_factory=list)
    dry_run: bool = False
    idempotent_hit: bool = False
