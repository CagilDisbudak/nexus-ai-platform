"""Prometheus metrics of the control plane (OBS-003, ADR-0040).

HTTP metrics use the same names as the FastAPI services (`service="control-plane"`). Gunicorn runs several worker
processes, so the container sets `PROMETHEUS_MULTIPROC_DIR` (tmpfs) and `/metrics` aggregates every worker. Domain
gauges (approvals, workflow runs, unpublished domain events) are counted from PostgreSQL at scrape time; the queries are
small aggregate counts. `/metrics` is served on the internal network only (the edge does not route it).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator

from django.db import connection
from django.http import HttpRequest, HttpResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.multiprocess import MultiProcessCollector

SERVICE = "control-plane"
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300)
HTTP_REQUESTS = Counter(
    "nexus_http_requests_total",
    "HTTP requests handled, by service, method, route template, and status code.",
    ["service", "method", "route", "status"],
)
HTTP_DURATION = Histogram(
    "nexus_http_request_duration_seconds",
    "HTTP request duration, by route template.",
    ["service", "method", "route"],
    buckets=_BUCKETS,
)

_GAUGES = (
    (
        "nexus_approval_requests",
        "Approval requests by status.",
        ("status",),
        "SELECT status, count(*) FROM approvals_approvalrequest GROUP BY status",
    ),
    (
        "nexus_workflow_runs",
        "Workflow runs by status.",
        ("status",),
        "SELECT status, count(*) FROM workflows_workflowrun GROUP BY status",
    ),
    (
        "nexus_domain_events_unpublished",
        "Outbox domain events not yet published to Kafka, by event type.",
        ("event_type",),
        "SELECT event_type, count(*) FROM events_domainevent WHERE published_at IS NULL GROUP BY event_type",
    ),
)


class DatabaseCollector:
    def collect(self) -> Iterator[Metric]:
        with connection.cursor() as cursor:
            for name, documentation, labels, sql in _GAUGES:
                gauge = GaugeMetricFamily(name, documentation, labels=list(labels))
                cursor.execute(sql)
                for row in cursor.fetchall():
                    gauge.add_metric([str(value) for value in row[:-1]], float(row[-1]))
                yield gauge


def metrics_view(_request: HttpRequest) -> HttpResponse:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
    else:
        registry = CollectorRegistry()
        for collector in (HTTP_REQUESTS, HTTP_DURATION):
            registry.register(collector)
    registry.register(DatabaseCollector())
    return HttpResponse(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)


class MetricsMiddleware:
    """Counts requests by route template (never the raw path)."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        import time

        started = time.perf_counter()
        response = self.get_response(request)
        if request.path.startswith("/health/") or request.path == "/metrics":
            return response
        match = getattr(request, "resolver_match", None)
        route = str(match.route) if match is not None and match.route else "unmatched"
        method = request.method or ""
        HTTP_REQUESTS.labels(SERVICE, method, route, str(response.status_code)).inc()
        HTTP_DURATION.labels(SERVICE, method, route).observe(time.perf_counter() - started)
        return response


__all__ = ["REGISTRY", "MetricsMiddleware", "metrics_view"]
