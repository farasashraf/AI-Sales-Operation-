"""CRM field allowlist enforcement for outbound writes."""

from typing import Any


class FieldAllowlistViolation(ValueError):
    """Raised in strict mode when a payload includes unapproved CRM fields."""


def enforce_field_allowlist(
    payload: dict[str, Any],
    allowed_fields: list[str],
    strict_mode: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Filter `payload` to `allowed_fields`, returning `(sanitized_payload, dropped_keys)`.

    In `strict_mode`, any disallowed key raises `FieldAllowlistViolation`.
    """
    allowed_set = set(allowed_fields)
    sanitized: dict[str, Any] = {}
    dropped: list[str] = []

    for key, value in payload.items():
        if key in allowed_set:
            sanitized[key] = value
        else:
            dropped.append(key)

    if strict_mode and dropped:
        raise FieldAllowlistViolation(
            f"Disallowed CRM fields blocked by strict allowlist: {', '.join(sorted(dropped))}"
        )

    return sanitized, dropped
