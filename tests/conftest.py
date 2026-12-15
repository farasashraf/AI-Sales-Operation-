"""Shared pytest fixtures using isolated in-memory SQLite and MemorySaver."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sales_ops.api.app import create_app
from sales_ops.config.credentials import EnvTenantCredentialProvider
from sales_ops.config.settings import AppSettings
from sales_ops.orchestrator.service import WorkflowService

REPO_ROOT = Path(__file__).resolve().parent.parent
TENANT_DIR = REPO_ROOT / "configs" / "tenants"


@pytest.fixture()
def test_settings() -> AppSettings:
    return AppSettings(
        database_url="sqlite:///:memory:",
        checkpointer_db_path=":memory:",
        tenant_config_dir=str(TENANT_DIR),
        adapter_mode="mock",
        llm_mode="mock",
        global_kill_switch=False,
        default_dry_run=False,
    )


@pytest.fixture()
def test_credentials() -> EnvTenantCredentialProvider:
    return EnvTenantCredentialProvider(
        env={
            "TENANT_ACME_BANT_SLACK_SIGNING_SECRET": "acme-slack-secret-123",
            "TENANT_ENTERPRISE_MEDDIC_SLACK_SIGNING_SECRET": "ent-slack-secret-456",
        },
        allow_fallback=False,
    )


@pytest.fixture()
def workflow_service(
    test_settings: AppSettings, test_credentials: EnvTenantCredentialProvider
) -> WorkflowService:
    service = WorkflowService.from_settings(
        settings=test_settings,
        use_memory_checkpointer=True,
        credentials=test_credentials,
    )
    yield service
    service.close()


@pytest.fixture()
def api_client(workflow_service: WorkflowService) -> TestClient:
    app = create_app(workflow_service=workflow_service)
    with TestClient(app) as client:
        yield client
