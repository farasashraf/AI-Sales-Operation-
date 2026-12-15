"""In-memory mock comms adapter capturing Slack approval cards and summaries."""

from threading import Lock
from typing import Any


class MockCommsAdapter:
    """Captures outbound Slack messages for inspection in tests and CLI demos."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._seq = 0
        self.approval_messages: list[dict[str, Any]] = []
        self.summary_messages: list[dict[str, Any]] = []

    def _next_ts(self) -> str:
        self._seq += 1
        return f"1734250000.{self._seq:06d}"

    def post_approval_request(
        self,
        *,
        tenant_id: str,
        channel_id: str,
        run_id: str,
        approval_id: str,
        reason: str,
        blocks: list[dict[str, Any]],
        fallback_text: str,
    ) -> str:
        with self._lock:
            ts = self._next_ts()
            self.approval_messages.append(
                {
                    "ts": ts,
                    "tenant_id": tenant_id,
                    "channel_id": channel_id,
                    "run_id": run_id,
                    "approval_id": approval_id,
                    "reason": reason,
                    "blocks": blocks,
                    "fallback_text": fallback_text,
                }
            )
            return ts

    def post_summary(
        self,
        *,
        tenant_id: str,
        channel_id: str,
        run_id: str,
        blocks: list[dict[str, Any]],
        fallback_text: str,
    ) -> str:
        with self._lock:
            ts = self._next_ts()
            self.summary_messages.append(
                {
                    "ts": ts,
                    "tenant_id": tenant_id,
                    "channel_id": channel_id,
                    "run_id": run_id,
                    "blocks": blocks,
                    "fallback_text": fallback_text,
                }
            )
            return ts
