"""Comms adapter implementations (Slack & Mock)."""

from sales_ops.adapters.comms.mock import MockCommsAdapter
from sales_ops.adapters.comms.slack import (
    SlackCommsAdapter,
    build_approval_blocks,
    build_summary_blocks,
    verify_slack_signature,
)

__all__ = [
    "MockCommsAdapter",
    "SlackCommsAdapter",
    "build_approval_blocks",
    "build_summary_blocks",
    "verify_slack_signature",
]
