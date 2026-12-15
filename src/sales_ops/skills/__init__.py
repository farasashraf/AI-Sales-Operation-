"""Narrow, single-responsibility workflow skills."""

from sales_ops.skills.crm_sync import run_create_deal_skill, run_sync_contact_and_note_skill
from sales_ops.skills.enrich import run_enrich_skill
from sales_ops.skills.qualify import run_qualify_skill
from sales_ops.skills.stubs import FollowUpSkill, ScheduleSkill, SummarizeSkill

__all__ = [
    "FollowUpSkill",
    "ScheduleSkill",
    "SummarizeSkill",
    "run_create_deal_skill",
    "run_enrich_skill",
    "run_qualify_skill",
    "run_sync_contact_and_note_skill",
]
