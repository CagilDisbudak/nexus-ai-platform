"""Tracing and Prometheus metrics for NexusAI FastAPI services (OBS-003, ADR-0040).

`setup_observability(app, ...)` configures OTLP tracing (no-op without an endpoint), instruments FastAPI (health and
metrics paths excluded), outgoing httpx calls (W3C trace context propagation), and SQLAlchemy, and adds `GET /metrics`
in the Prometheus text format. The metrics endpoint is not routed by the edge; Prometheus scrapes it on the internal
network.

HTTP metrics are recorded by `RequestContextMiddleware` through `observe_http` with the matched route template, never
the raw path, so IDs do not explode label cardinality.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from typing import Any

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from nexus_common.telemetry import TelemetryEnv, configure_tracing

SERVICE: dict[str, str] = {"name": "unknown"}
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300)

HTTP_REQUESTS = Counter(
    "nexus_http_requests_total",
    "HTTP requests handled, by service, method, route template, and status code.",
    ["service", "method", "route", "status"],
)
HTTP_DURATION = Histogram(
    "nexus_http_request_duration_seconds",
    "HTTP request duration (until the response started streaming its end), by route template.",
    ["service", "method", "route"],
    buckets=LATENCY_BUCKETS,
)
SERVICE_INFO = Gauge(
    "nexus_service_info", "Service identity and version (value 1).", ["service", "version"]
)


def route_template(scope: MutableMapping[str, Any]) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else "unmatched"


def observe_http(scope: MutableMapping[str, Any], status: int, seconds: float) -> None:
    path = str(scope.get("path", ""))
    if path.startswith("/health/") or path == "/metrics":
        return
    route = route_template(scope)
    method = str(scope.get("method", ""))
    service = SERVICE["name"]
    HTTP_REQUESTS.labels(service, method, route, str(status)).inc()
    HTTP_DURATION.labels(service, method, route).observe(seconds)


def setup_observability(
    app: FastAPI,
    *,
    service: str,
    version: str,
    environment: str,
    env: TelemetryEnv | None = None,
) -> None:
    """Configure tracing from `NEXUS_OTEL_*`/`NEXUS_TELEMETRY_*` and expose `/metrics`."""
    env = env or TelemetryEnv.from_environment()
    SERVICE["name"] = service
    SERVICE_INFO.labels(service, version).set(1)
    provider = configure_tracing(
        service,
        endpoint=env.endpoint,
        environment=environment,
        sensitive_keys=env.sensitive_keys,
        capture_content=env.capture_content,
    )
    if provider is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="health/live,health/ready,metrics")
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        HTTPXClientInstrumentor().instrument()  # type: ignore[no-untyped-call]
        # Engines created afterwards (in the lifespan) get database spans; statements carry no parameters.
        SQLAlchemyInstrumentor().instrument()  # type: ignore[no-untyped-call]

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def setup_worker_tracing(
    service: str, *, environment: str, env: TelemetryEnv | None = None
) -> bool:
    """Tracing for Celery workers: outgoing httpx calls, database spans, and Celery task spans."""
    env = env or TelemetryEnv.from_environment()
    SERVICE["name"] = service
    provider = configure_tracing(
        service,
        endpoint=env.endpoint,
        environment=environment,
        sensitive_keys=env.sensitive_keys,
        capture_content=env.capture_content,
    )
    if provider is None:
        return False
    from opentelemetry.instrumentation.celery import CeleryInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    HTTPXClientInstrumentor().instrument()  # type: ignore[no-untyped-call]
    SQLAlchemyInstrumentor().instrument()  # type: ignore[no-untyped-call]
    CeleryInstrumentor().instrument()  # type: ignore[no-untyped-call]
    return True
