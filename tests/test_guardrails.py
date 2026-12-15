"""Tests for CRM field allowlist, step idempotency, rate limiting, kill switch, and PII."""

from pathlib import Path

import pytest

from sales_ops.config.settings import AppSettings
from sales_ops.config.tenant import TenantConfigRegistry
from sales_ops.db.engine import create_db_engine, create_session_factory, init_db
from sales_ops.db.repository import SalesOpsRepository
from sales_ops.guardrails.allowlist import FieldAllowlistViolation, enforce_field_allowlist
from sales_ops.guardrails.idempotency import StepIdempotencyGuard
from sales_ops.guardrails.kill_switch import KillSwitchActiveError, assert_not_killed
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.guardrails.rate_limit import RateLimitExceededError, SlidingWindowRateLimiter

TENANT_DIR = Path(__file__).resolve().parent.parent / "configs" / "tenants"


def test_allowlist_strip_mode_filters_disallowed_fields():
    payload = {"email": "a@b.com", "firstname": "Ada", "secret_ssn": "123-45-6789", "spam": True}
    sanitized, dropped = enforce_field_allowlist(
        payload, allowed_fields=["email", "firstname"], strict_mode=False
    )
    assert sanitized == {"email": "a@b.com", "firstname": "Ada"}
    assert set(dropped) == {"secret_ssn", "spam"}


def test_allowlist_strict_mode_raises_on_disallowed_field():
    payload = {"email": "a@b.com", "unauthorized_field": "nope"}
    with pytest.raises(FieldAllowlistViolation):
        enforce_field_allowlist(payload, allowed_fields=["email"], strict_mode=True)


def test_step_idempotency_executes_external_fn_once():
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    repo = SalesOpsRepository(create_session_factory(engine))
    guard = StepIdempotencyGuard(repo)

    calls = 0

    def external_write():
        nonlocal calls
        calls += 1
        return {"contact_id": "hs_001", "action": "created"}

    res1, hit1 = guard.execute_once(tenant_id="acme_bant", step_key="k1", fn=external_write)
    res2, hit2 = guard.execute_once(tenant_id="acme_bant", step_key="k1", fn=external_write)

    assert calls == 1
    assert hit1 is False
    assert hit2 is True
    assert res1 == res2 == {"contact_id": "hs_001", "action": "created"}


def test_sliding_window_rate_limiter_enforces_quota_and_recovers():
    now = 1000.0
    limiter = SlidingWindowRateLimiter(clock=lambda: now, window_seconds=60.0)

    limiter.check("acme_bant", limit_per_minute=2)
    limiter.check("acme_bant", limit_per_minute=2)
    with pytest.raises(RateLimitExceededError):
        limiter.check("acme_bant", limit_per_minute=2)

    # Other tenant has independent bucket
    limiter.check("enterprise_meddic", limit_per_minute=2)

    # Advance clock past 60s window
    now += 61.0
    limiter.check("acme_bant", limit_per_minute=2)


def test_kill_switch_blocks_global_and_tenant():
    registry = TenantConfigRegistry(TENANT_DIR)
    tenant = registry.get("acme_bant")

    global_killed = AppSettings(global_kill_switch=True)
    with pytest.raises(KillSwitchActiveError):
        assert_not_killed(global_killed, tenant)

    tenant_killed = tenant.model_copy(
        update={"guardrails": tenant.guardrails.model_copy(update={"kill_switch": True})}
    )
    with pytest.raises(KillSwitchActiveError):
        assert_not_killed(AppSettings(global_kill_switch=False), tenant_killed)


def test_sanitize_pii_masks_emails_and_phones():
    raw = {
        "email": "morgan.chen@megacorp.com",
        "nested": [{"phone": "+1 (555) 867-5309", "note": "Reach morgan.chen@megacorp.com"}],
    }
    redacted = sanitize_pii(raw, enabled=True)
    assert "morgan.chen@megacorp.com" not in str(redacted)
    assert "m***@megacorp.com" in redacted["email"]
    assert "***-***-5309" in redacted["nested"][0]["phone"]
    assert sanitize_pii(raw, enabled=False) == raw
