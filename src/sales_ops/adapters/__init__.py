"""Pluggable integration adapters and tenant-aware registry."""

from sales_ops.adapters.protocols import (
    CalendarAdapter,
    CommsAdapter,
    CRMAdapter,
    EmailAdapter,
    EnrichmentAdapter,
    TranscriptAdapter,
)

__all__ = [
    "CRMAdapter",
    "CalendarAdapter",
    "CommsAdapter",
    "EmailAdapter",
    "EnrichmentAdapter",
    "TranscriptAdapter",
]
