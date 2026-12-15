"""Pluggable provider protocols for Week 1 (Enrich, CRM, Comms) and Weeks 2-4 stubs."""

from datetime import datetime
from typing import Any, Protocol

from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent


class EnrichmentAdapter(Protocol):
    """Pulls company and contact firmographic data."""

    def enrich_lead(self, lead: InboundLeadEvent) -> EnrichedProfile:
        """Return structured firmographic & contact profile for `lead`."""
        ...


class CRMAdapter(Protocol):
    """Creates/updates contacts, notes, and deals in the client's CRM."""

    def upsert_contact(
        self, *, tenant_id: str, email: str, properties: dict[str, Any]
    ) -> dict[str, Any]:
        """Idempotently create or update a contact by email."""
        ...

    def create_note(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        deal_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        """Create an activity note associated with a contact and/or deal."""
        ...

    def create_deal(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a CRM deal and associate it with `contact_id`."""
        ...


class CommsAdapter(Protocol):
    """Posts Slack summaries and interactive approval requests."""

    def post_approval_request(
        self,
        *,
        tenant_id: str,
        channel_id: str,
        run_id: str,
        approval_id: str,
        reason: str,
        blocks: list[dict[str, Any]],
        fallback_text: str,
    ) -> str:
        """Send an interactive approval message and return its message timestamp (`ts`)."""
        ...

    def post_summary(
        self,
        *,
        tenant_id: str,
        channel_id: str,
        run_id: str,
        blocks: list[dict[str, Any]],
        fallback_text: str,
    ) -> str:
        """Post a lead qualification summary message and return its message timestamp (`ts`)."""
        ...


# --- Week 2-4 Extension Protocols (Google Workspace & Transcripts) ---


class CalendarAdapter(Protocol):
    """Week 2 extension: Google Calendar / Microsoft Graph availability & booking."""

    def list_available_slots(
        self,
        *,
        tenant_id: str,
        owner_email: str,
        start_at: datetime,
        end_at: datetime,
        duration_minutes: int = 30,
    ) -> list[dict[str, str]]:
        ...

    def book_meeting(
        self,
        *,
        tenant_id: str,
        owner_email: str,
        attendee_email: str,
        start_at: datetime,
        duration_minutes: int,
        title: str,
    ) -> dict[str, Any]:
        ...


class EmailAdapter(Protocol):
    """Week 3 extension: Gmail / Outlook draft & sequence delivery."""

    def create_draft(
        self,
        *,
        tenant_id: str,
        to_email: str,
        subject: str,
        body_text: str,
    ) -> dict[str, Any]:
        ...

    def send_email(
        self,
        *,
        tenant_id: str,
        to_email: str,
        subject: str,
        body_text: str,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        ...


class TranscriptAdapter(Protocol):
    """Week 4 extension: Fireflies / Gong / Zoom call transcript retrieval."""

    def fetch_transcript(self, *, tenant_id: str, call_id: str) -> dict[str, Any]:
        ...
