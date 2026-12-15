"""Lead intake, HITL approval, and Slack interactive webhook endpoints."""

import hashlib
import json
from urllib.parse import parse_qs

from fastapi import APIRouter, Header, HTTPException, Query, Request

from sales_ops.adapters.comms.slack import verify_slack_signature
from sales_ops.config.tenant import TenantNotFoundError
from sales_ops.db.repository import ApprovalAlreadyResolvedError, RecordNotFoundError
from sales_ops.guardrails.allowlist import FieldAllowlistViolation
from sales_ops.guardrails.kill_switch import KillSwitchActiveError
from sales_ops.guardrails.rate_limit import RateLimitExceededError
from sales_ops.orchestrator.service import WorkflowService
from sales_ops.schemas.approval import ApprovalDecision, TriggerRunResponse
from sales_ops.schemas.lead import InboundLeadEvent

router = APIRouter(tags=["webhooks"])


def _get_service(request: Request) -> WorkflowService:
    return request.app.state.workflow_service


def _default_idempotency_key(tenant_id: str, lead: InboundLeadEvent) -> str:
    canonical = json.dumps(
        {
            "tenant_id": tenant_id,
            "email": lead.email.lower(),
            "company": lead.company,
            "source": lead.source.value,
            "external_id": lead.external_id,
            "message": lead.message,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _translate_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (TenantNotFoundError, RecordNotFoundError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, KillSwitchActiveError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, RateLimitExceededError):
        return HTTPException(status_code=429, detail=str(exc))
    if isinstance(exc, ApprovalAlreadyResolvedError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, FieldAllowlistViolation):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.post("/v1/tenants/{tenant_id}/leads", response_model=TriggerRunResponse)
def ingest_lead(
    tenant_id: str,
    lead: InboundLeadEvent,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    dry_run: bool | None = Query(default=None),
) -> TriggerRunResponse:
    """Ingest a lead event and run the deterministic qualification + CRM sync workflow."""
    service = _get_service(request)
    key = idempotency_key or _default_idempotency_key(tenant_id, lead)
    try:
        return service.trigger_lead_workflow(
            tenant_id=tenant_id,
            lead_event=lead,
            idempotency_key=key,
            dry_run_override=dry_run,
        )
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post(
    "/v1/tenants/{tenant_id}/approvals/{approval_id}/decision",
    response_model=TriggerRunResponse,
)
def submit_approval_decision(
    tenant_id: str,
    approval_id: str,
    decision: ApprovalDecision,
    request: Request,
) -> TriggerRunResponse:
    """Approve or reject a paused deal creation request and resume the LangGraph thread."""
    service = _get_service(request)
    try:
        return service.resume_approval(
            tenant_id=tenant_id,
            approval_id=approval_id,
            decision=decision,
        )
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/v1/webhooks/slack/interactions")
async def slack_interaction_webhook(
    request: Request,
    x_slack_request_timestamp: str = Header(default="", alias="X-Slack-Request-Timestamp"),
    x_slack_signature: str = Header(default="", alias="X-Slack-Signature"),
) -> dict:
    """Handle Slack interactive Block Kit button clicks with HMAC-SHA256 verification."""
    raw_body = await request.body()
    parsed_form = parse_qs(raw_body.decode("utf-8"))
    payload_list = parsed_form.get("payload")
    if not payload_list:
        raise HTTPException(status_code=400, detail="Missing Slack interaction payload.")

    try:
        payload = json.loads(payload_list[0])
        actions = payload.get("actions") or []
        action = actions[0]
        action_id = action["action_id"]
        action_value = json.loads(action["value"])
        tenant_id = action_value["tenant_id"]
        approval_id = action_value["approval_id"]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"Malformed Slack payload: {exc}") from exc

    service = _get_service(request)
    signing_secret = service.adapter_registry.get_slack_signing_secret(tenant_id)
    if not signing_secret:
        raise HTTPException(
            status_code=401,
            detail=f"Slack signing secret is not configured for tenant '{tenant_id}'.",
        )

    if not verify_slack_signature(
        signing_secret=signing_secret,
        timestamp=x_slack_request_timestamp,
        raw_body=raw_body,
        signature=x_slack_signature,
    ):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    reviewer = (payload.get("user") or {}).get("username") or "slack-reviewer"
    approved = action_id == "approve_deal"

    try:
        result = service.resume_approval(
            tenant_id=tenant_id,
            approval_id=approval_id,
            decision=ApprovalDecision(
                approved=approved,
                reviewer=reviewer,
                note=f"Slack action: {action_id}",
            ),
        )
    except Exception as exc:
        raise _translate_domain_error(exc) from exc

    return {
        "ok": True,
        "run_id": result.run_id,
        "status": result.status,
        "deal_id": result.crm_result.deal_id if result.crm_result else None,
    }
