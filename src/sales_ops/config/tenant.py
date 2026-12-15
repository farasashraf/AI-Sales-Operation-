"""Per-tenant YAML configuration models and registry."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class TenantNotFoundError(KeyError):
    """Raised when a requested tenant configuration does not exist."""


class RubricCriterion(BaseModel):
    """Single scored dimension in a BANT or MEDDIC qualification rubric."""

    name: str
    weight: int = Field(ge=1, le=100)
    description: str


class RubricConfig(BaseModel):
    """Qualification rubric configuration for a tenant."""

    framework: Literal["bant", "meddic"]
    min_qualify_score: int = Field(default=65, ge=0, le=100)
    criteria: list[RubricCriterion] = Field(min_length=1)
    ideal_industries: list[str] = Field(default_factory=list)
    min_employee_count: int = Field(default=50, ge=1)
    target_titles: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_weights_sum_to_100(self) -> "RubricConfig":
        total = sum(c.weight for c in self.criteria)
        if total != 100:
            raise ValueError(f"Rubric criteria weights must sum to 100, got {total}")
        return self


class CRMFieldAllowlist(BaseModel):
    """Explicit allowlists for CRM writes per object type."""

    contact: list[str] = Field(default_factory=list)
    deal: list[str] = Field(default_factory=list)
    note: list[str] = Field(default_factory=list)
    strict_mode: bool = False


class HITLPolicy(BaseModel):
    """Human-in-the-loop approval thresholds and Slack routing."""

    require_approval_for_deals_above_usd: float = Field(default=25000.0, ge=0.0)
    min_confidence_for_auto_deal: float = Field(default=0.75, ge=0.0, le=1.0)
    slack_channel_id: str = "#sales-ops-approvals"


class TenantGuardrails(BaseModel):
    """Per-tenant safety controls."""

    dry_run: bool = False
    kill_switch: bool = False
    rate_limit_per_minute: int = Field(default=60, ge=1)
    redact_pii_in_audit: bool = True


class TenantConfig(BaseModel):
    """Full client configuration loaded from YAML."""

    tenant_id: str = Field(pattern=r"^[a-z0-9_-]+$")
    display_name: str
    crm_provider: Literal["hubspot"] = "hubspot"
    enrichment_provider: Literal["apollo"] = "apollo"
    comms_provider: Literal["slack"] = "slack"
    rubric: RubricConfig
    crm_field_allowlist: CRMFieldAllowlist
    hitl: HITLPolicy
    guardrails: TenantGuardrails = Field(default_factory=TenantGuardrails)


class TenantConfigRegistry:
    """Loads, validates, and caches tenant YAML configs from disk."""

    def __init__(self, config_dir: str | Path) -> None:
        self.config_dir = Path(config_dir)
        self._cache: dict[str, TenantConfig] = {}

    def get(self, tenant_id: str) -> TenantConfig:
        """Return validated TenantConfig for `tenant_id` or raise TenantNotFoundError."""
        if tenant_id in self._cache:
            return self._cache[tenant_id]

        yaml_path = self.config_dir / f"{tenant_id}.yaml"
        if not yaml_path.exists():
            raise TenantNotFoundError(f"Tenant config not found: {tenant_id}")

        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        config = TenantConfig.model_validate(raw)
        if config.tenant_id != tenant_id:
            raise ValueError(
                f"Tenant config filename '{tenant_id}.yaml' does not match "
                f"tenant_id '{config.tenant_id}'"
            )
        self._cache[tenant_id] = config
        return config

    def list_tenant_ids(self) -> list[str]:
        """List all available tenant IDs from the config directory."""
        if not self.config_dir.exists():
            return []
        return sorted(p.stem for p in self.config_dir.glob("*.yaml"))

    def register(self, config: TenantConfig) -> None:
        """Register an in-memory TenantConfig (useful in tests)."""
        self._cache[config.tenant_id] = config
