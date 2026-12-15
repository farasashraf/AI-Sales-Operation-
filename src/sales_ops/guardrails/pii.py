"""PII redaction utilities for audit logs and telemetry."""

import re
from typing import Any

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]?\d{3,4}[\s.-]?(\d{4})(?!\d)"
)


def _mask_string(value: str) -> str:
    masked = _EMAIL_RE.sub(r"\1***@\2", value)
    masked = _PHONE_RE.sub(lambda m: f"***-***-{m.group(1)}", masked)
    return masked


def sanitize_pii(obj: Any, enabled: bool = True) -> Any:
    """Recursively mask emails and phone numbers when `enabled=True`."""
    if not enabled:
        return obj
    if isinstance(obj, str):
        return _mask_string(obj)
    if isinstance(obj, list):
        return [sanitize_pii(item, enabled=enabled) for item in obj]
    if isinstance(obj, tuple):
        return [sanitize_pii(item, enabled=enabled) for item in obj]
    if isinstance(obj, dict):
        return {k: sanitize_pii(v, enabled=enabled) for k, v in obj.items()}
    return obj
