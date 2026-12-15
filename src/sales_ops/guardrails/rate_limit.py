"""Per-tenant sliding-window rate limiter."""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from threading import Lock
from typing import Protocol


class RateLimitExceededError(RuntimeError):
    """Raised when a tenant exceeds its configured requests-per-minute quota."""


class RateLimiter(Protocol):
    """Protocol for rate limiting backends (in-memory, Redis, etc.)."""

    def check(self, tenant_id: str, limit_per_minute: int) -> None:
        """Record a request or raise `RateLimitExceededError`."""
        ...


class SlidingWindowRateLimiter:
    """Thread-safe in-memory 60-second sliding window rate limiter."""

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        window_seconds: float = 60.0,
    ) -> None:
        self._clock = time.monotonic if clock is None else clock
        self._window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, tenant_id: str, limit_per_minute: int) -> None:
        now = self._clock()
        cutoff = now - self._window_seconds
        with self._lock:
            bucket = self._hits[tenant_id]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit_per_minute:
                raise RateLimitExceededError(
                    f"Rate limit exceeded for tenant '{tenant_id}' "
                    f"({limit_per_minute} requests per {int(self._window_seconds)}s)."
                )
            bucket.append(now)
