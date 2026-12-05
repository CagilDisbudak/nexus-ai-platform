"""Provider-neutral request, result, stream, and error types."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class ErrorKind(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    CONNECTION = "connection"
    AUTH = "auth"
    NOT_FOUND = "not_found"
    BAD_REQUEST = "bad_request"
    CONTEXT_LENGTH = "context_length"
    CONTENT_POLICY = "content_policy"
    POLICY_BLOCKED = "policy_blocked"
    UNKNOWN = "unknown"


_RETRYABLE = {
    ErrorKind.TIMEOUT,
    ErrorKind.RATE_LIMITED,
    ErrorKind.UNAVAILABLE,
    ErrorKind.CONNECTION,
}
# Provider-side problems where another model may succeed; client errors (bad request, context length,
# content policy) would fail the same way elsewhere, so they never trigger fallback.
_FALLBACK = _RETRYABLE | {
    ErrorKind.AUTH,
    ErrorKind.NOT_FOUND,
    ErrorKind.POLICY_BLOCKED,
    ErrorKind.UNKNOWN,
}
_CIRCUIT_FAILURE = _RETRYABLE | {ErrorKind.UNKNOWN}


class ProviderError(Exception):
    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in _RETRYABLE

    @property
    def fallback_eligible(self) -> bool:
        return self.kind in _FALLBACK

    @property
    def counts_as_provider_failure(self) -> bool:
        return self.kind in _CIRCUIT_FAILURE


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int
    estimated: bool = False
    # Tokens the model spent on hidden reasoning (included in output_tokens; never exposed as content).
    reasoning_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(slots=True)
class ChatRequest:
    messages: list[dict[str, Any]]
    max_tokens: int
    temperature: float | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    response_format: dict[str, Any] | None = None
    reasoning_effort: str | None = None


@dataclass(slots=True)
class ChatResult:
    content: str | None
    tool_calls: list[dict[str, Any]] | None
    finish_reason: str
    usage: Usage
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ContentDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ReasoningProgress:
    """The model is producing hidden reasoning. Carries no content: chain-of-thought is never exposed."""


@dataclass(slots=True)
class StreamFinished:
    finish_reason: str
    usage: Usage
    tool_calls: list[dict[str, Any]] | None = field(default=None)


StreamEvent = ContentDelta | ReasoningProgress | StreamFinished


class ChatProvider(Protocol):
    simulated: bool

    async def complete(self, request: ChatRequest) -> ChatResult: ...

    def stream(self, request: ChatRequest) -> AsyncIterator[StreamEvent]: ...
