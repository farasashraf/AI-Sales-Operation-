"""Week 2-4 typed skill stubs (Calendar Scheduling, Email Follow-Ups, Call Summarization)."""

from datetime import datetime

from pydantic import BaseModel, Field


class ScheduleSlotRequest(BaseModel):
    tenant_id: str
    run_id: str
    owner_email: str
    prospect_email: str
    duration_minutes: int = 30


class ScheduleResult(BaseModel):
    proposed_slots: list[str] = Field(default_factory=list)
    booked_event_id: str | None = None


class FollowUpDraftRequest(BaseModel):
    tenant_id: str
    run_id: str
    prospect_email: str
    sequence_step: int = 1


class FollowUpDraftResult(BaseModel):
    subject: str
    body_text: str
    requires_approval: bool = True


class CallSummaryRequest(BaseModel):
    tenant_id: str
    call_id: str
    deal_id: str | None = None


class CallSummaryResult(BaseModel):
    summary: str
    action_items: list[str] = Field(default_factory=list)
    crm_fields_to_update: dict[str, str] = Field(default_factory=dict)


class ScheduleSkill:
    """Week 2: Reads Google Calendar / MS Graph availability, proposes slots, books meeting."""

    def execute(
        self, request: ScheduleSlotRequest, *, now: datetime | None = None
    ) -> ScheduleResult:
        raise NotImplementedError("ScheduleSkill is planned for Week 2.")


class FollowUpSkill:
    """Week 3: Drafts personalized Gmail/Outlook sequences with approval and reply stop."""

    def execute(self, request: FollowUpDraftRequest) -> FollowUpDraftResult:
        raise NotImplementedError("FollowUpSkill is planned for Week 3.")


class SummarizeSkill:
    """Week 4: Turns Fireflies/Gong/Zoom transcripts into notes, tasks, and CRM updates."""

    def execute(self, request: CallSummaryRequest) -> CallSummaryResult:
        raise NotImplementedError("SummarizeSkill is planned for Week 4.")
