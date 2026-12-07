"""Provider translation through the LiteLLM SDK (ADR-0005). The LiteLLM Proxy server is never used.

Retries are disabled inside LiteLLM (``num_retries=0``): the gateway applies its own retry, circuit-breaker,
and fallback policy so behavior is consistent across providers and observable.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import litellm
from litellm import exceptions as llm_errors

from nexus_gateway.providers import bedrock
from nexus_gateway.providers.types import (
    ChatRequest,
    ChatResult,
    ContentDelta,
    ErrorKind,
    ProviderError,
    ReasoningProgress,
    StreamEvent,
    StreamFinished,
    Usage,
)
from nexus_gateway.tokens import count_message_tokens, count_text_tokens

litellm.suppress_debug_info = True
litellm.drop_params = False

LITELLM_PREFIX = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "bedrock": "bedrock",
    "ollama": "ollama_chat",
    "lm_studio": "lm_studio",
    "openai_compatible": "openai",
}
# OpenAI-compatible clients require some key even when the server ignores it (LM Studio, many vLLM setups).
_PLACEHOLDER_KEY = "not-required"
# OpenAI-compatible servers accept `reasoning_effort` in the request body even where LiteLLM does not map it.
_PASSTHROUGH_REASONING = {"lm_studio", "openai_compatible"}
REASONING_IGNORED = "reasoning_effort was ignored because this model does not support it."
REASONING_EXHAUSTED = (
    "The model used the whole max_tokens budget for hidden reasoning and produced no answer. "
    "Increase max_tokens or set reasoning_effort to 'none'."
)


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    value = headers.get("retry-after") if headers is not None else None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _is_connection_failure(exc: BaseException) -> bool:
    """LiteLLM wraps some connection failures (for example LM Studio being offline) in generic errors."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (llm_errors.APIConnectionError, httpx.ConnectError)):
            return True
        current = current.__cause__ or current.__context__
    return "connection error" in str(exc).lower()


def classify_error(exc: Exception) -> ProviderError:
    status = getattr(exc, "status_code", None)
    message = f"{type(exc).__name__}: {str(exc)[:400]}"
    if not isinstance(exc, llm_errors.Timeout) and _is_connection_failure(exc):
        return ProviderError(
            ErrorKind.CONNECTION, message, status=status if isinstance(status, int) else None
        )
    ordered: list[tuple[type[BaseException] | tuple[type[BaseException], ...], ErrorKind]] = [
        (llm_errors.ContextWindowExceededError, ErrorKind.CONTEXT_LENGTH),
        (llm_errors.ContentPolicyViolationError, ErrorKind.CONTENT_POLICY),
        ((llm_errors.Timeout, asyncio.TimeoutError, httpx.TimeoutException), ErrorKind.TIMEOUT),
        (llm_errors.RateLimitError, ErrorKind.RATE_LIMITED),
        ((llm_errors.APIConnectionError, httpx.ConnectError), ErrorKind.CONNECTION),
        (
            (
                llm_errors.ServiceUnavailableError,
                llm_errors.InternalServerError,
                llm_errors.BadGatewayError,
            ),
            ErrorKind.UNAVAILABLE,
        ),
        ((llm_errors.AuthenticationError, llm_errors.PermissionDeniedError), ErrorKind.AUTH),
        (llm_errors.NotFoundError, ErrorKind.NOT_FOUND),
        (
            (
                llm_errors.BadRequestError,
                llm_errors.UnprocessableEntityError,
                llm_errors.UnsupportedParamsError,
            ),
            ErrorKind.BAD_REQUEST,
        ),
    ]
    for types, kind in ordered:
        if isinstance(exc, types):
            return ProviderError(kind, message, status=status, retry_after=_retry_after(exc))
    if isinstance(status, int) and status >= 500:
        return ProviderError(ErrorKind.UNAVAILABLE, message, status=status)
    return ProviderError(
        ErrorKind.UNKNOWN, message, status=status if isinstance(status, int) else None
    )


def _reasoning_tokens(raw: Any) -> int:
    details = getattr(raw, "completion_tokens_details", None) if raw is not None else None
    value = getattr(details, "reasoning_tokens", None) if details is not None else None
    return value if isinstance(value, int) else 0


def _usage(raw: Any, request: ChatRequest, output_text: str) -> Usage:
    prompt = getattr(raw, "prompt_tokens", None) if raw is not None else None
    completion = getattr(raw, "completion_tokens", None) if raw is not None else None
    if isinstance(prompt, int) and isinstance(completion, int):
        return Usage(prompt, completion, estimated=False, reasoning_tokens=_reasoning_tokens(raw))
    return Usage(
        count_message_tokens(request.messages, request.tools),
        count_text_tokens(output_text),
        estimated=True,
    )


class LiteLLMProvider:
    simulated = False

    def __init__(
        self,
        *,
        kind: str,
        model: str,
        base_url: str | None,
        api_key: str | None,
        timeout: float,
        settings: dict[str, Any] | None = None,
    ) -> None:
        self.kind = kind
        self.settings = settings or {}
        self.model = f"{LITELLM_PREFIX[kind]}/{model}"
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout
        self.warnings: list[str] = []

    def _reasoning_arguments(self, effort: str | None) -> dict[str, Any]:
        if effort is None:
            return {}
        if self.kind in _PASSTHROUGH_REASONING:
            return {"extra_body": {"reasoning_effort": effort}}
        prefix, _, model = self.model.partition("/")
        supported = (
            litellm.get_supported_openai_params(model=model, custom_llm_provider=prefix) or []
        )
        if "reasoning_effort" in supported and effort != "none":
            return {"reasoning_effort": effort}
        if effort != "none":
            self.warnings.append(REASONING_IGNORED)
        return {}

    def _arguments(self, request: ChatRequest, *, stream: bool) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "model": self.model,
            "messages": request.messages,
            "max_tokens": request.max_tokens,
            "timeout": self.timeout,
            "num_retries": 0,
            "stream": stream,
        }
        if self.base_url:
            arguments["api_base"] = self.base_url
        if self.api_key:
            arguments["api_key"] = self.api_key
        elif self.kind in {"lm_studio", "openai_compatible", "ollama"}:
            arguments["api_key"] = _PLACEHOLDER_KEY
        if self.kind == "bedrock":
            # Region from the provider settings; credentials: Bedrock API key or the AWS default chain (IAM role).
            arguments.update(bedrock.litellm_arguments(self.settings))
        if request.temperature is not None:
            arguments["temperature"] = request.temperature
        if request.tools:
            arguments["tools"] = request.tools
            if request.tool_choice is not None:
                arguments["tool_choice"] = request.tool_choice
        if request.response_format:
            arguments["response_format"] = request.response_format
        if stream:
            arguments["stream_options"] = {"include_usage": True}
        arguments.update(self._reasoning_arguments(request.reasoning_effort))
        return arguments

    async def complete(self, request: ChatRequest) -> ChatResult:
        try:
            response: Any = await litellm.acompletion(**self._arguments(request, stream=False))
        except Exception as exc:
            raise classify_error(exc) from exc
        choice = response.choices[0]
        message = choice.message
        content = getattr(message, "content", None)
        raw_calls = getattr(message, "tool_calls", None) or None
        tool_calls = (
            [call.model_dump() if hasattr(call, "model_dump") else dict(call) for call in raw_calls]
            if raw_calls
            else None
        )
        usage = _usage(getattr(response, "usage", None), request, content or "")
        finish_reason = str(getattr(choice, "finish_reason", None) or "stop")
        warnings = list(self.warnings)
        if not content and not tool_calls and usage.reasoning_tokens and finish_reason == "length":
            warnings.append(REASONING_EXHAUSTED)
        return ChatResult(content, tool_calls, finish_reason, usage, warnings)

    async def stream(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        try:
            response: Any = await litellm.acompletion(**self._arguments(request, stream=True))
        except Exception as exc:
            raise classify_error(exc) from exc
        text_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        finish_reason = "stop"
        usage_raw: Any = None
        reasoning_announced = False
        try:
            async for chunk in response:
                usage_raw = getattr(chunk, "usage", None) or usage_raw
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                choice = choices[0]
                if getattr(choice, "finish_reason", None):
                    finish_reason = str(choice.finish_reason)
                delta = getattr(choice, "delta", None)
                if delta is None:
                    continue
                if getattr(delta, "reasoning_content", None) and not reasoning_announced:
                    reasoning_announced = True
                    yield ReasoningProgress()
                if getattr(delta, "content", None):
                    text_parts.append(delta.content)
                    yield ContentDelta(delta.content)
                for fragment in getattr(delta, "tool_calls", None) or []:
                    entry = calls.setdefault(
                        int(getattr(fragment, "index", 0) or 0),
                        {"id": None, "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if getattr(fragment, "id", None):
                        entry["id"] = fragment.id
                    function = getattr(fragment, "function", None)
                    if function is not None:
                        entry["function"]["name"] += getattr(function, "name", None) or ""
                        entry["function"]["arguments"] += getattr(function, "arguments", None) or ""
        except Exception as exc:
            raise classify_error(exc) from exc
        tool_calls = [calls[index] for index in sorted(calls)] or None
        yield StreamFinished(
            finish_reason, _usage(usage_raw, request, "".join(text_parts)), tool_calls
        )
