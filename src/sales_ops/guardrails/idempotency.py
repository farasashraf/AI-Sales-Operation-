"""Step-level idempotency wrapper preventing duplicate external writes on retries."""

from collections.abc import Callable
from typing import Any

from sales_ops.db.repository import SalesOpsRepository


class StepIdempotencyGuard:
    """Executes an external mutation at most once per `(tenant_id, step_key)`."""

    def __init__(self, repo: SalesOpsRepository) -> None:
        self._repo = repo

    def execute_once(
        self,
        *,
        tenant_id: str,
        step_key: str,
        fn: Callable[[], dict[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        """Return `(result_dict, idempotent_hit)` from cache or fresh execution."""
        cached = self._repo.get_step_idempotency(tenant_id=tenant_id, step_key=step_key)
        if cached is not None:
            return cached, True

        result = fn()
        self._repo.save_step_idempotency(tenant_id=tenant_id, step_key=step_key, result=result)
        return result, False
