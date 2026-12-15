"""Guardrails for CRM writes, idempotency, rate limits, kill switches, and PII redaction."""

from sales_ops.guardrails.allowlist import FieldAllowlistViolation, enforce_field_allowlist
from sales_ops.guardrails.idempotency import StepIdempotencyGuard
from sales_ops.guardrails.kill_switch import KillSwitchActiveError, assert_not_killed
from sales_ops.guardrails.pii import sanitize_pii
from sales_ops.guardrails.rate_limit import (
    RateLimiter,
    RateLimitExceededError,
    SlidingWindowRateLimiter,
)

__all__ = [
    "FieldAllowlistViolation",
    "KillSwitchActiveError",
    "RateLimitExceededError",
    "RateLimiter",
    "SlidingWindowRateLimiter",
    "StepIdempotencyGuard",
    "assert_not_killed",
    "enforce_field_allowlist",
    "sanitize_pii",
]
