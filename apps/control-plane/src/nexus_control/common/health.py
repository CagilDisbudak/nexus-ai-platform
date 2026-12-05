"""Liveness and readiness probes, and the authenticated system health endpoint."""

from __future__ import annotations

import time
from typing import Any

from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control import __version__

_migrations_verified = False


def _pending_migrations() -> int:
    """Count unapplied migrations; once all are applied the result is cached for the process lifetime."""
    global _migrations_verified  # noqa: PLW0603 - process-level cache of an idempotent fact
    if _migrations_verified:
        return 0
    executor = MigrationExecutor(connection)
    pending = len(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    _migrations_verified = pending == 0
    return pending


def _check_database() -> dict[str, Any]:
    started = time.perf_counter()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        pending = _pending_migrations()
    except Exception as exc:  # noqa: BLE001 - reported as an unhealthy component
        return {"status": "down", "error": type(exc).__name__}
    latency = round((time.perf_counter() - started) * 1000, 2)
    if pending:
        return {"status": "degraded", "latency_ms": latency, "pending_migrations": pending}
    return {"status": "up", "latency_ms": latency}


def _check_cache() -> dict[str, Any]:
    started = time.perf_counter()
    try:
        cache.set("health:probe", "1", timeout=5)
        ok = cache.get("health:probe") == "1"
    except Exception as exc:  # noqa: BLE001 - reported as an unhealthy component
        return {"status": "down", "error": type(exc).__name__}
    latency = round((time.perf_counter() - started) * 1000, 2)
    return {"status": "up" if ok else "down", "latency_ms": latency}


def _components() -> dict[str, dict[str, Any]]:
    return {"database": _check_database(), "cache": _check_cache()}


def _overall(components: dict[str, dict[str, Any]]) -> str:
    statuses = {component["status"] for component in components.values()}
    if "down" in statuses:
        return "down"
    if "degraded" in statuses:
        return "degraded"
    return "up"


def liveness(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "up"})


def readiness(request: HttpRequest) -> JsonResponse:
    components = _components()
    overall = _overall(components)
    return JsonResponse(
        {"status": overall, "components": components}, status=200 if overall == "up" else 503
    )


class SystemHealthView(APIView):
    """Health of the control plane and its dependencies, for the dashboard."""

    @extend_schema(
        operation_id="system_health",
        responses=inline_serializer(
            "SystemHealth",
            {
                "status": serializers.ChoiceField(choices=["up", "degraded", "down"]),
                "version": serializers.CharField(),
                "checked_at": serializers.DateTimeField(),
                "components": serializers.DictField(child=serializers.DictField()),
            },
        ),
    )
    def get(self, request: Request) -> Response:
        components = _components()
        return Response(
            {
                "status": _overall(components),
                "version": __version__,
                "checked_at": timezone.now(),
                "components": components,
            }
        )
