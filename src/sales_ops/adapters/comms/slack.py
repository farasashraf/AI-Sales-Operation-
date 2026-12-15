"""Slack Block Kit comms adapter and webhook HMAC signature verifier."""

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from sales_ops.schemas.crm import CRMSyncResult
from sales_ops.schemas.lead import InboundLeadEvent, QualificationResult


def verify_slack_signature(
    *,
    signing_secret: str,
    timestamp: str,
    raw_body: bytes,
    signature: str,
    now: float | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Slack request signature (`v0=hmac_sha256`) with replay protection."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False

    current_time = time.time() if now is None else now
    if abs(current_time - ts_int) > tolerance_seconds:
        return False

    basestring = f"v0:{timestamp}:".encode("utf-8") + raw_body
    digest = hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    expected = f"v0={digest}"
    return hmac.compare_digest(expected, signature)


def build_approval_blocks(
    *,
    tenant_id: str,
    run_id: str,
    approval_id: str,
    lead: InboundLeadEvent,
    qualification: QualificationResult,
    reason: str,
) -> list[dict[str, Any]]:
    """Build Slack Block Kit interactive card for deal creation approval."""
    deal_val = qualification.estimated_deal_value_usd or lead.estimated_deal_value_usd or 0.0
    action_payload = json.dumps(
        {"tenant_id": tenant_id, "run_id": run_id, "approval_id": approval_id}
    )
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Deal Approval Required ({tenant_id})",
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Company:*\n{lead.company}"},
                {"type": "mrkdwn", "text": f"*Contact:*\n{lead.full_name} ({lead.email})"},
                {
                    "type": "mrkdwn",
                    "text": f"*Score ({qualification.framework.upper()}):*\n"
                    f"{qualification.total_score}/100 ({qualification.tier.value})",
                },
                {
                    "type": "mrkdwn",
                    "text": f"*Est. Value / Confidence:*\n"
                    f"${deal_val:,.0f} / {qualification.confidence:.0%}",
                },
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Gate Trigger:* {reason}"},
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Approve Deal"},
                    "action_id": "approve_deal",
                    "value": action_payload,
                },
                {
                    "type": "button",
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "action_id": "reject_deal",
                    "value": action_payload,
                },
            ],
        },
    ]


def build_summary_blocks(
    *,
    tenant_id: str,
    run_id: str,
    lead: InboundLeadEvent,
    qualification: QualificationResult,
    crm_result: CRMSyncResult | None,
    final_status: str,
) -> list[dict[str, Any]]:
    """Build Slack Block Kit summary message after workflow completion."""
    contact_id = crm_result.contact_id if crm_result else None
    deal_id = crm_result.deal_id if crm_result else None
    return [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"Lead Processed: {lead.company} [{final_status}]",
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Tenant:*\n{tenant_id}"},
                {"type": "mrkdwn", "text": f"*Run ID:*\n{run_id}"},
                {
                    "type": "mrkdwn",
                    "text": f"*Qualification:*\n{qualification.total_score}/100 "
                    f"({qualification.tier.value}, {qualification.next_action.value})",
                },
                {
                    "type": "mrkdwn",
                    "text": (
                        f"*CRM Records:*\n"
                        f"Contact={contact_id or 'none'} | Deal={deal_id or 'none'}"
                    ),
                },
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Summary Note:* {qualification.recommended_owner_note}",
            },
        },
    ]


class SlackCommsAdapter:
    """Posts Block Kit messages using Slack Web API (`chat.postMessage`)."""

    POST_URL = "https://slack.com/api/chat.postMessage"

    def __init__(self, bot_token: str, timeout: float = 10.0) -> None:
        self._headers = {
            "Authorization": f"Bearer {bot_token}",
            "Content-Type": "application/json",
        }
        self._timeout = timeout

    def _post(
        self, *, channel_id: str, blocks: list[dict[str, Any]], fallback_text: str
    ) -> str:
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                self.POST_URL,
                headers=self._headers,
                json={"channel": channel_id, "text": fallback_text, "blocks": blocks},
            )
            resp.raise_for_status()
            data = resp.json()
            if not data.get("ok"):
                raise RuntimeError(f"Slack API error: {data.get('error', 'unknown_error')}")
            return str(data["ts"])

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
        return self._post(channel_id=channel_id, blocks=blocks, fallback_text=fallback_text)

    def post_summary(
        self,
        *,
        tenant_id: str,
        channel_id: str,
        run_id: str,
        blocks: list[dict[str, Any]],
        fallback_text: str,
    ) -> str:
        return self._post(channel_id=channel_id, blocks=blocks, fallback_text=fallback_text)
