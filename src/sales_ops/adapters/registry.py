"""Tenant-aware adapter and LLM client factory registry."""

from sales_ops.adapters.comms.mock import MockCommsAdapter
from sales_ops.adapters.comms.slack import SlackCommsAdapter
from sales_ops.adapters.crm.hubspot import HubSpotCRMAdapter
from sales_ops.adapters.crm.mock import MockCRMAdapter
from sales_ops.adapters.enrichment.apollo import ApolloEnrichmentAdapter
from sales_ops.adapters.enrichment.mock import MockEnrichmentAdapter
from sales_ops.adapters.protocols import CommsAdapter, CRMAdapter, EnrichmentAdapter
from sales_ops.config.credentials import CredentialProvider
from sales_ops.config.settings import AppSettings
from sales_ops.llm.anthropic_client import AnthropicLLMClient
from sales_ops.llm.mock_client import MockLLMClient
from sales_ops.llm.observability import ObservabilityTracer
from sales_ops.llm.protocol import LLMClient


class AdapterRegistry:
    """Resolves isolated per-tenant live or mock adapters and LLM clients."""

    def __init__(
        self,
        *,
        settings: AppSettings,
        credentials: CredentialProvider,
        tracer: ObservabilityTracer | None = None,
    ) -> None:
        self._settings = settings
        self._credentials = credentials
        self._tracer = tracer or ObservabilityTracer(langfuse_enabled=settings.langfuse_enabled)
        self._mock_enrichment = MockEnrichmentAdapter()
        self._mock_crm = MockCRMAdapter()
        self._mock_comms = MockCommsAdapter()
        self._mock_llm = MockLLMClient(tracer=self._tracer)

    @property
    def mock_crm(self) -> MockCRMAdapter:
        return self._mock_crm

    @property
    def mock_comms(self) -> MockCommsAdapter:
        return self._mock_comms

    def get_enrichment(self, tenant_id: str) -> EnrichmentAdapter:
        if self._settings.adapter_mode == "mock":
            return self._mock_enrichment
        api_key = self._credentials.get_secret(tenant_id, "APOLLO_API_KEY")
        if not api_key:
            raise ValueError(f"Missing APOLLO_API_KEY for tenant '{tenant_id}'")
        return ApolloEnrichmentAdapter(api_key=api_key)

    def get_crm(self, tenant_id: str) -> CRMAdapter:
        if self._settings.adapter_mode == "mock":
            return self._mock_crm
        token = self._credentials.get_secret(tenant_id, "HUBSPOT_TOKEN")
        if not token:
            raise ValueError(f"Missing HUBSPOT_TOKEN for tenant '{tenant_id}'")
        return HubSpotCRMAdapter(access_token=token)

    def get_comms(self, tenant_id: str) -> CommsAdapter:
        if self._settings.adapter_mode == "mock":
            return self._mock_comms
        token = self._credentials.get_secret(tenant_id, "SLACK_BOT_TOKEN")
        if not token:
            raise ValueError(f"Missing SLACK_BOT_TOKEN for tenant '{tenant_id}'")
        return SlackCommsAdapter(bot_token=token)

    def get_slack_signing_secret(self, tenant_id: str) -> str | None:
        return self._credentials.get_secret(tenant_id, "SLACK_SIGNING_SECRET")

    def get_llm(self, tenant_id: str) -> LLMClient:
        if self._settings.llm_mode == "mock":
            return self._mock_llm
        api_key = self._credentials.get_secret(tenant_id, "ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError(f"Missing ANTHROPIC_API_KEY for tenant '{tenant_id}'")
        return AnthropicLLMClient(
            api_key=api_key,
            model=self._settings.anthropic_model,
            tracer=self._tracer,
        )
