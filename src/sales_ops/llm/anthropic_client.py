"""Anthropic Claude Messages API client with forced tool_use Pydantic validation."""

from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from sales_ops.llm.observability import ObservabilityTracer, TraceContext

T = TypeVar("T", bound=BaseModel)


class AnthropicLLMClient:
    """Calls Claude via the Anthropic SDK with strict schema-enforced tool_use."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "claude-sonnet-4-20250514",
        max_tokens: int = 1500,
        max_retries: int = 1,
        tracer: ObservabilityTracer | None = None,
    ) -> None:
        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._max_tokens = max_tokens
        self._max_retries = max_retries
        self._tracer = tracer or ObservabilityTracer(langfuse_enabled=False)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        trace: TraceContext | None = None,
    ) -> T:
        tool_name = f"emit_{response_model.__name__.lower()}"
        tool_def: dict[str, Any] = {
            "name": tool_name,
            "description": f"Return a strictly valid {response_model.__name__} JSON payload.",
            "input_schema": response_model.model_json_schema(),
        }

        messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        last_error: Exception | None = None

        for _ in range(self._max_retries + 1):
            response = self._client.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system_prompt,
                tools=[tool_def],  # type: ignore[arg-type]
                tool_choice={"type": "tool", "name": tool_name},  # type: ignore[arg-type]
                messages=messages,  # type: ignore[arg-type]
            )

            tool_input: dict[str, Any] | None = None
            for block in response.content:
                if getattr(block, "type", None) == "tool_use" and block.name == tool_name:
                    tool_input = dict(block.input)
                    break

            if tool_input is None:
                last_error = ValueError("Claude response did not include expected tool_use block.")
                messages.append(
                    {
                        "role": "user",
                        "content": f"You must call the `{tool_name}` tool with valid JSON.",
                    }
                )
                continue

            try:
                parsed = response_model.model_validate(tool_input)
                self._tracer.record_llm_call(
                    trace=trace,
                    provider="anthropic",
                    model=self._model,
                    output_summary=parsed.model_dump(mode="json"),
                )
                return parsed
            except ValidationError as exc:
                last_error = exc
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous tool call failed schema validation: {exc}. "
                            f"Please re-call `{tool_name}` fixing all validation errors."
                        ),
                    }
                )

        raise RuntimeError(f"Failed to obtain valid structured output: {last_error}")
