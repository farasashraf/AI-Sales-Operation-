"""Global and per-tenant kill switch enforcement."""

from sales_ops.config.settings import AppSettings
from sales_ops.config.tenant import TenantConfig


class KillSwitchActiveError(RuntimeError):
    """Raised when global or tenant-level kill switch halts execution."""


def assert_not_killed(settings: AppSettings, tenant: TenantConfig) -> None:
    """Raise `KillSwitchActiveError` if global or tenant kill switch is enabled."""
    if settings.global_kill_switch:
        raise KillSwitchActiveError("Global sales-ops kill switch is active.")
    if tenant.guardrails.kill_switch:
        raise KillSwitchActiveError(
            f"Kill switch is active for tenant '{tenant.tenant_id}'."
        )
