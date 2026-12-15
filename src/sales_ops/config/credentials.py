"""Per-tenant isolated credential resolution."""

import os
import re
from collections.abc import Mapping
from typing import Protocol


def _normalize_env_part(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", value.upper()).strip("_")


class CredentialProvider(Protocol):
    """Protocol for resolving secrets scoped to a specific client tenant."""

    def get_secret(self, tenant_id: str, key: str) -> str | None:
        """Return secret value for `(tenant_id, key)` or None if unavailable."""
        ...


class EnvTenantCredentialProvider:
    """Resolves `TENANT_<TENANT_ID>_<KEY>` strictly before optional global fallback."""

    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        allow_fallback: bool = True,
    ) -> None:
        self._env = os.environ if env is None else env
        self._allow_fallback = allow_fallback

    def get_secret(self, tenant_id: str, key: str) -> str | None:
        normalized_tenant = _normalize_env_part(tenant_id)
        normalized_key = _normalize_env_part(key)
        scoped_key = f"TENANT_{normalized_tenant}_{normalized_key}"

        scoped_value = self._env.get(scoped_key)
        if scoped_value:
            return scoped_value

        if self._allow_fallback:
            fallback_value = self._env.get(normalized_key)
            if fallback_value:
                return fallback_value

        return None
