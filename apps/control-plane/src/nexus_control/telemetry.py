"""Tracing of the control plane (ADR-0040): Django requests, PostgreSQL (psycopg), and httpx (workflow bridge)."""

from __future__ import annotations

from nexus_common.telemetry import TelemetryEnv, configure_tracing
from nexus_control.config import get_settings


def setup_tracing() -> bool:
    env = TelemetryEnv.from_environment()
    provider = configure_tracing(
        "control-plane",
        endpoint=env.endpoint,
        environment=get_settings().environment,
        sensitive_keys=env.sensitive_keys,
        capture_content=env.capture_content,
    )
    if provider is None:
        return False
    from opentelemetry.instrumentation.django import DjangoInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

    DjangoInstrumentor().instrument(excluded_urls="health/live,health/ready,metrics")  # type: ignore[no-untyped-call]
    PsycopgInstrumentor().instrument()  # type: ignore[no-untyped-call]
    HTTPXClientInstrumentor().instrument()  # type: ignore[no-untyped-call]
    return True
