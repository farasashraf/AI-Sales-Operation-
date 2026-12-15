"""FastAPI REST and Slack webhook endpoint tests."""

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from sales_ops.orchestrator.service import WorkflowService


def test_health_and_unknown_tenant(api_client: TestClient):
    health = api_client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    missing = api_client.post(
        "/v1/tenants/unknown_co/leads",
        json={
            "email": "a@b.com",
            "full_name": "A B",
            "company": "B",
        },
    )
    assert missing.status_code == 404


def test_rest_lead_intake_and_run_inspection(api_client: TestClient):
    resp = api_client.post(
        "/v1/tenants/acme_bant/leads",
        headers={"Idempotency-Key": "api-key-1"},
        json={
            "email": "alex.rivera@fastgrow.io",
            "full_name": "Alex Rivera",
            "company": "FastGrow Software",
            "domain": "fastgrow.io",
            "title": "VP of Revenue Operations",
            "message": "Evaluating automation this month; budget approved.",
            "estimated_deal_value_usd": 15000.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "completed"
    assert body["crm_result"]["deal_id"] is not None

    replay = api_client.post(
        "/v1/tenants/acme_bant/leads",
        headers={"Idempotency-Key": "api-key-1"},
        json={
            "email": "alex.rivera@fastgrow.io",
            "full_name": "Alex Rivera",
            "company": "FastGrow Software",
            "domain": "fastgrow.io",
            "title": "VP of Revenue Operations",
            "message": "Evaluating automation this month; budget approved.",
            "estimated_deal_value_usd": 15000.0,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["run_id"] == body["run_id"]

    detail = api_client.get(f"/v1/tenants/acme_bant/runs/{body['run_id']}")
    assert detail.status_code == 200
    assert len(detail.json()["audit_logs"]) >= 4


def test_slack_webhook_hmac_verification_and_resume(
    api_client: TestClient, workflow_service: WorkflowService
):
    paused = api_client.post(
        "/v1/tenants/enterprise_meddic/leads",
        headers={"Idempotency-Key": "slack-flow-1"},
        json={
            "email": "morgan.chen@megacorp.com",
            "full_name": "Morgan Chen",
            "company": "MegaCorp Enterprise",
            "domain": "megacorp.com",
            "title": "Chief Revenue Officer",
            "message": "Urgent enterprise RFP for Q1; budget approved.",
            "estimated_deal_value_usd": 80000.0,
        },
    ).json()
    assert paused["status"] == "awaiting_approval"
    approval_id = paused["approval_id"]

    approvals = api_client.get(
        "/v1/tenants/enterprise_meddic/approvals", params={"status": "pending"}
    )
    assert approvals.status_code == 200
    assert len(approvals.json()) == 1

    slack_payload = {
        "user": {"username": "deal-desk-lead"},
        "actions": [
            {
                "action_id": "approve_deal",
                "value": json.dumps(
                    {
                        "tenant_id": "enterprise_meddic",
                        "run_id": paused["run_id"],
                        "approval_id": approval_id,
                    }
                ),
            }
        ],
    }
    raw_body = urlencode({"payload": json.dumps(slack_payload)}).encode("utf-8")
    ts = str(int(time.time()))

    # Invalid signature -> 401
    bad_resp = api_client.post(
        "/v1/webhooks/slack/interactions",
        content=raw_body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": "v0=deadbeef",
        },
    )
    assert bad_resp.status_code == 401

    # Valid signature -> 200 & resumes deal creation
    secret = "ent-slack-secret-456".encode("utf-8")
    msg = f"v0:{ts}:".encode("utf-8") + raw_body
    sig = "v0=" + hmac.new(secret, msg, hashlib.sha256).hexdigest()

    good_resp = api_client.post(
        "/v1/webhooks/slack/interactions",
        content=raw_body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": sig,
        },
    )
    assert good_resp.status_code == 200
    assert good_resp.json()["ok"] is True
    assert good_resp.json()["status"] == "completed"
    assert good_resp.json()["deal_id"] is not None


def test_kill_switch_returns_503_via_api(
    api_client: TestClient, workflow_service: WorkflowService
):
    workflow_service.settings.global_kill_switch = True
    resp = api_client.post(
        "/v1/tenants/acme_bant/leads",
        json={"email": "a@fastgrow.io", "full_name": "Alex", "company": "FastGrow"},
    )
    assert resp.status_code == 503
