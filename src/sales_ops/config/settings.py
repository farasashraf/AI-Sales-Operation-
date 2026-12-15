"""Application-wide runtime settings."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Global runtime configuration loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./sales_ops.db"
    checkpointer_db_path: str = "./sales_ops_checkpoints.db"
    tenant_config_dir: str = "configs/tenants"

    adapter_mode: Literal["mock", "live"] = "mock"
    llm_mode: Literal["mock", "anthropic"] = "mock"
    anthropic_model: str = "claude-sonnet-4-20250514"

    global_kill_switch: bool = False
    default_dry_run: bool = False
    allow_fallback_global_credentials: bool = True
    langfuse_enabled: bool = False
