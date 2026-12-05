"""HTTP middleware: correlation IDs, request size limits, and structured access logs."""

from __future__ import annotations

import re
import time
from collections.abc import Callable

import structlog
from django.http import HttpRequest, HttpResponse, JsonResponse

from nexus_control.common.context import RequestContext, request_context
from nexus_control.common.ids import uuid7
from nexus_control.common.network import get_client_ip, get_user_agent
from nexus_control.config import get_settings

CORRELATION_HEADER = "X-Request-ID"
_VALID_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")

logger = structlog.get_logger("nexus.access")


class CorrelationIdMiddleware:
    """Accept a well-formed ``X-Request-ID`` or generate one, and expose it to logs and services."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.headers.get(CORRELATION_HEADER, "")
        correlation_id = incoming if _VALID_CORRELATION_ID.match(incoming) else str(uuid7())
        request.correlation_id = correlation_id  # type: ignore[attr-defined]
        context = RequestContext(
            correlation_id=correlation_id,
            client_ip=get_client_ip(request),
            user_agent=get_user_agent(request),
        )
        with (
            request_context(context),
            structlog.contextvars.bound_contextvars(correlation_id=correlation_id),
        ):
            response = self.get_response(request)
        response[CORRELATION_HEADER] = correlation_id
        return response


class RequestSizeLimitMiddleware:
    """Reject bodies larger than ``NEXUS_MAX_REQUEST_BYTES`` before they are read (413)."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response
        self.limit = get_settings().max_request_bytes

    def __call__(self, request: HttpRequest) -> HttpResponse:
        content_length = request.META.get("CONTENT_LENGTH")
        if content_length:
            try:
                too_large = int(content_length) > self.limit
            except ValueError:
                too_large = False
            if too_large:
                return JsonResponse(
                    {
                        "type": "urn:nexus:problem:payload_too_large",
                        "title": "Payload too large",
                        "status": 413,
                        "detail": f"Request bodies are limited to {self.limit} bytes.",
                        "code": "payload_too_large",
                        "instance": request.path,
                        "correlation_id": getattr(request, "correlation_id", None),
                    },
                    status=413,
                    content_type="application/problem+json",
                )
        return self.get_response(request)


class AccessLogMiddleware:
    """Emit one structured log line per request (path only — query strings may carry secrets)."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        started = time.perf_counter()
        response = self.get_response(request)
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        if request.path.startswith("/health/"):
            return response
        user = getattr(request, "user", None)
        user_id = (
            str(user.pk) if user is not None and getattr(user, "is_authenticated", False) else None
        )
        log = logger.warning if response.status_code >= 500 else logger.info
        log(
            "http_request",
            method=request.method,
            path=request.path,
            status=response.status_code,
            duration_ms=duration_ms,
            user_id=user_id,
        )
        return response
