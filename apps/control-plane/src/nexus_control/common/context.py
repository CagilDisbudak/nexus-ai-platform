"""Request-scoped context available to services without passing HTTP objects around.

Middleware populates the context for HTTP requests; background jobs set it explicitly. Services read it to
stamp audit events and logs with correlation IDs and client metadata.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RequestContext:
    correlation_id: str
    client_ip: str | None = None
    user_agent: str | None = None


_SYSTEM_CONTEXT = RequestContext(correlation_id="system")
_current: ContextVar[RequestContext] = ContextVar("nexus_request_context", default=_SYSTEM_CONTEXT)


def get_request_context() -> RequestContext:
    return _current.get()


@contextmanager
def request_context(context: RequestContext) -> Iterator[RequestContext]:
    token = _current.set(context)
    try:
        yield context
    finally:
        _current.reset(token)
