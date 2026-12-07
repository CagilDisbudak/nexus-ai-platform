"""Pure ASGI middleware (safe for streaming responses): correlation IDs, size limits, access logs."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import structlog
from opentelemetry import trace

from nexus_common.ids import uuid7
from nexus_service.context import RequestContext, reset_request_context, set_request_context
from nexus_service.observability import observe_http

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_VALID_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")
logger = structlog.get_logger("nexus.access")


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            try:
                return str(value.decode("latin-1"))
            except UnicodeDecodeError:
                return None
    return None


def _normalize_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(scope: Scope, trusted_proxy_count: int) -> str | None:
    if trusted_proxy_count > 0:
        forwarded = _header(scope, b"x-forwarded-for") or ""
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if len(hops) >= trusted_proxy_count:
            candidate = _normalize_ip(hops[-trusted_proxy_count])
            if candidate:
                return candidate
    client = scope.get("client")
    return _normalize_ip(client[0]) if client else None


class RequestContextMiddleware:
    """Assigns the correlation ID, enforces the request size limit, and emits one access log line."""

    def __init__(self, app: ASGIApp, *, trusted_proxy_count: int, max_request_bytes: int) -> None:
        self.app = app
        self.trusted_proxy_count = trusted_proxy_count
        self.max_request_bytes = max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = _header(scope, b"x-request-id") or ""
        correlation_id = incoming if _VALID_CORRELATION_ID.match(incoming) else str(uuid7())
        user_agent = (_header(scope, b"user-agent") or "")[:512] or None
        token = set_request_context(
            RequestContext(
                correlation_id=correlation_id,
                client_ip=client_ip(scope, self.trusted_proxy_count),
                user_agent=user_agent,
            )
        )
        started = time.perf_counter()
        status_holder = {"status": 500}

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", correlation_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            length = _header(scope, b"content-length")
            if length and length.isdigit() and int(length) > self.max_request_bytes:
                await self._reject_too_large(scope, send_with_header, correlation_id)
                return
            # The correlation ID joins the trace (FastAPI's server span is current when tracing is on).
            trace.get_current_span().set_attribute("nexus.correlation_id", correlation_id)
            with structlog.contextvars.bound_contextvars(correlation_id=correlation_id):
                await self.app(scope, receive, send_with_header)
        finally:
            path = scope.get("path", "")
            observe_http(scope, status_holder["status"], time.perf_counter() - started)
            if not path.startswith("/health/") and path != "/metrics":
                logger.info(
                    "http_request",
                    method=scope.get("method"),
                    path=path,
                    status=status_holder["status"],
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    correlation_id=correlation_id,
                )
            reset_request_context(token)

    async def _reject_too_large(self, scope: Scope, send: Send, correlation_id: str) -> None:
        body = json.dumps(
            {
                "type": "urn:nexus:problem:payload_too_large",
                "title": "Payload too large",
                "status": 413,
                "detail": f"Request bodies are limited to {self.max_request_bytes} bytes.",
                "code": "payload_too_large",
                "instance": scope.get("path"),
                "correlation_id": correlation_id,
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/problem+json")],
            }
        )
        await send({"type": "http.response.body", "body": body})
