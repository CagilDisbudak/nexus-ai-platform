"""Request-scoped context (correlation ID, client metadata) for logs, audit events, and outbound calls."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RequestContext:
    correlation_id: str
    client_ip: str | None = None
    user_agent: str | None = None


_SYSTEM_CONTEXT = RequestContext(correlation_id="system")
_current: ContextVar[RequestContext] = ContextVar(
    "nexus_gateway_request_context", default=_SYSTEM_CONTEXT
)


def get_request_context() -> RequestContext:
    return _current.get()


def set_request_context(context: RequestContext) -> object:
    return _current.set(context)


def reset_request_context(token: object) -> None:
    _current.reset(token)  # type: ignore[arg-type]
