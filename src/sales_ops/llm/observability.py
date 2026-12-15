"""Structured logging and optional Langfuse trace hooks."""

import json
import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("sales_ops.observability")


@dataclass(slots=True)
class TraceContext:
    tenant_id: str
    run_id: str
    step_name: str


class ObservabilityTracer:
    """Emits structured execution telemetry and optional Langfuse spans."""

    def __init__(self, langfuse_enabled: bool = False) -> None:
        self._langfuse_enabled = langfuse_enabled
        self._langfuse: Any = None
        if langfuse_enabled:
            try:
                from langfuse import Langfuse  # type: ignore[import-not-found]

                self._langfuse = Langfuse()
            except Exception:
                self._langfuse = None

    def record_llm_call(
        self,
        *,
        trace: TraceContext | None,
        provider: str,
        model: str,
        output_summary: dict[str, Any],
    ) -> None:
        payload = {
            "event": "llm_structured_call",
            "provider": provider,
            "model": model,
            "tenant_id": trace.tenant_id if trace else None,
            "run_id": trace.run_id if trace else None,
            "step_name": trace.step_name if trace else None,
            "output_summary": output_summary,
        }
        logger.info(json.dumps(payload, default=str))

        if self._langfuse is not None and trace is not None:
            try:
                lf_trace = self._langfuse.trace(
                    name=trace.step_name,
                    user_id=trace.tenant_id,
                    session_id=trace.run_id,
                )
                lf_trace.generation(
                    name=f"{provider}:{model}",
                    model=model,
                    output=output_summary,
                )
            except Exception:
                logger.debug("Langfuse telemetry emission failed; continuing safely.")
