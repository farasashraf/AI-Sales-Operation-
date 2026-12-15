"""Protocol for structured LLM invocations."""

from typing import Protocol, TypeVar

from pydantic import BaseModel

from sales_ops.llm.observability import TraceContext

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    """Thin abstraction over LLM providers returning validated Pydantic outputs."""

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        trace: TraceContext | None = None,
    ) -> T:
        """Invoke the LLM and validate its output against `response_model`."""
        ...
