"""CRM adapter implementations (HubSpot & Mock)."""

from sales_ops.adapters.crm.hubspot import HubSpotCRMAdapter
from sales_ops.adapters.crm.mock import MockCRMAdapter

__all__ = ["HubSpotCRMAdapter", "MockCRMAdapter"]
