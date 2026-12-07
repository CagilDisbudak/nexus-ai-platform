"""Telemetry: redaction before export (OBS-005), log/trace correlation and execution traces (OBS-006), and the
gateway's model-call metrics and generation spans (OBS-002). Uses an in-memory exporter in place of the collector."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
import structlog
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode
from prometheus_client import REGISTRY

from nexus_common import telemetry
from nexus_common.telemetry import RedactingExporter, RedactionPolicy, execution_trace, mask_secrets
from tests.conftest import Tenant, add_principal, auth, chat, create_model, create_provider

SECRETS = [
    "Bearer abcdefghijklmnopqrstuvwxyz123456",
    "sk-proj-ABCDEFGHIJKLMNOPQRSTUV",
    "nxk_live_0123456789abcdefghij",
    "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVlLWhlcmU",
    "hunter2-password-value",
    "postgresql://nexus:db-secret-pw@postgres:5432/nexus",
    # A fake key body; the markers are assembled so secret scanners do not flag this fixture.
    "-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END " + "PRIVATE KEY-----",
    "123-45-6789",
]


@pytest.fixture(scope="session")
def exporter() -> Iterator[InMemorySpanExporter]:
    memory = InMemorySpanExporter()
    telemetry.reset_for_tests()
    provider = telemetry.configure_tracing(
        "llm-gateway", endpoint=None, exporter=memory, sensitive_keys=["customer.ssn"]
    )
    assert isinstance(provider, TracerProvider)
    yield memory
    provider.shutdown()


def exported(exporter: InMemorySpanExporter) -> list[dict[str, Any]]:
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    provider.force_flush()
    return [json.loads(span.to_json()) for span in exporter.get_finished_spans()]


def test_secrets_never_reach_the_exporter() -> None:
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    policy = RedactionPolicy(sensitive_keys=frozenset({"customer.ssn"}))
    provider.add_span_processor(SimpleSpanProcessor(RedactingExporter(memory, policy)))
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span(
        "call",
        attributes={
            "http.request.header.authorization": SECRETS[0],
            "llm.api_key": SECRETS[1],
            "message": f"retrying with {SECRETS[1]} and {SECRETS[2]} after {SECRETS[3]}",
            "user.password": SECRETS[4],
            "db.connection_string": SECRETS[5],
            "error.detail": f"failed: {SECRETS[6]}",
            "customer.ssn": SECRETS[7],
            "session.token_count": 3,
            "gen_ai.prompt": "Confidential board minutes",
            "url.full": "https://api.example.com/v1?api_key=abcd1234secret&page=2",
            "nexus.execution_id": "01a25200-0000-7000-8000-000000000001",
        },
    ) as span:
        span.add_event("retry", {"authorization": SECRETS[0], "note": f"key {SECRETS[1]}"})
        span.set_status(Status(StatusCode.ERROR, f"upstream said {SECRETS[0]}"))

    [record] = memory.get_finished_spans()
    text = record.to_json()
    for secret in [*SECRETS, "Confidential board minutes", "abcd1234secret", "db-secret-pw"]:
        assert secret not in text, secret
    attributes = dict(record.attributes or {})
    assert attributes["http.request.header.authorization"] == "[REDACTED]"
    assert attributes["customer.ssn"] == "[REDACTED]"
    assert attributes["session.token_count"] == 3  # numbers are not secrets by name alone
    assert "gen_ai.prompt" not in attributes
    assert attributes["url.full"] == "https://api.example.com/v1?api_key=[REDACTED]&page=2"
    assert attributes["db.connection_string"] == "postgresql://[REDACTED]@postgres:5432/nexus"
    # Identifiers that are not secrets stay usable for correlation.
    assert attributes["nexus.execution_id"] == "01a25200-0000-7000-8000-000000000001"


def test_content_capture_still_masks_credentials() -> None:
    policy = RedactionPolicy(capture_content=True)
    assert policy.value("gen_ai.prompt", f"Use {SECRETS[1]} please") == "Use [REDACTED] please"
    assert policy.value("gen_ai.prompt", "x" * 5000).endswith("…")
    assert mask_secrets("token=abc123 password=pw") == "token=[REDACTED] password=[REDACTED]"


def test_logs_carry_the_trace_and_span_ids(exporter: InMemorySpanExporter) -> None:
    captured: list[dict[str, Any]] = []
    structlog.configure(
        processors=[
            telemetry.add_trace_ids,
            lambda _l, _m, event: captured.append(dict(event)) or event,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.ReturnLoggerFactory(),
    )
    try:
        with telemetry.tracer().start_as_current_span("work") as span:
            structlog.get_logger().info("inside")
        expected = format(span.get_span_context().trace_id, "032x")
        assert captured[-1]["trace_id"] == expected
        assert captured[-1]["span_id"] == format(span.get_span_context().span_id, "016x")
    finally:
        structlog.reset_defaults()
        logging.getLogger().handlers.clear()


def test_every_span_of_an_execution_shares_its_trace(exporter: InMemorySpanExporter) -> None:
    execution_id = uuid.uuid4()
    for attempt in range(2):  # for example the first run and the resume after an approval
        with (
            execution_trace(execution_id),
            telemetry.tracer().start_as_current_span(f"run {attempt}"),
        ):
            pass
    spans = [span for span in exported(exporter) if span["name"].startswith("run ")]
    assert {span["context"]["trace_id"] for span in spans[-2:]} == {f"0x{execution_id.hex}"}


@pytest.mark.anyio
async def test_model_calls_record_metrics_and_a_generation_span(
    exporter: InMemorySpanExporter, client: httpx.AsyncClient, tenant: Tenant, authorizer: Any
) -> None:
    provider = await create_provider(client, tenant, name="Telemetry sim")
    alias = f"telemetry-{uuid.uuid4().hex[:6]}"
    await create_model(client, tenant, provider["id"], alias, input_cost_per_million="1.00",
                       output_cost_per_million="2.00")  # fmt: skip
    execution_id = str(uuid.uuid4())
    token, _ = add_principal(
        authorizer,
        organization_id=tenant.organization_id,
        workspaces={tenant.workspace_id: "internal"},
    )
    # A delegation issued to the agent engine for one execution (as the control plane resolves it).
    authorizer.principals[token] = replace(
        authorizer.principals[token],
        acting_service="agent-engine",
        delegation_reference=execution_id,
    )
    before = REGISTRY.get_sample_value(
        "nexus_llm_requests_total",
        {"provider": "deterministic", "model": alias, "status": "success"},
    )
    secret_prompt = "Quarterly revenue is 42 million; CONFIDENTIAL-MARKER"
    response = await client.post(
        "/api/v1/llm/chat/completions",
        json={
            "workspace_id": str(tenant.workspace_id),
            "model": alias,
            "max_tokens": 32,
            "messages": [{"role": "user", "content": secret_prompt}],
        },
        headers=auth(token),
    )
    assert response.status_code == 200, response.text

    after = REGISTRY.get_sample_value(
        "nexus_llm_requests_total",
        {"provider": "deterministic", "model": alias, "status": "success"},
    )
    assert (after or 0) - (before or 0) == 1
    tokens = REGISTRY.get_sample_value(
        "nexus_llm_tokens_total",
        {"provider": "deterministic", "model": alias, "direction": "input"},
    )
    assert tokens is not None
    assert tokens > 0
    spans = exported(exporter)
    [generation] = [span for span in spans if span["name"] == f"chat {alias}"]
    attributes = generation["attributes"]
    assert attributes["langfuse.observation.type"] == "generation"
    assert attributes["gen_ai.request.model"] == alias
    assert int(attributes["gen_ai.usage.input_tokens"]) > 0
    assert attributes["langfuse.session.id"] == execution_id
    assert attributes["nexus.acting_service"] == "agent-engine"
    server = [span for span in spans if span["attributes"].get("nexus.correlation_id")]
    assert server, "the HTTP server span carries the correlation ID"
    assert all("CONFIDENTIAL-MARKER" not in json.dumps(span) for span in spans)
    metrics = await client.get("/metrics")
    assert 'route="/api/v1/llm/chat/completions"' in metrics.text
    assert "CONFIDENTIAL-MARKER" not in metrics.text


@pytest.mark.anyio
async def test_simulated_failures_are_recorded_with_their_error_type(
    exporter: InMemorySpanExporter, client: httpx.AsyncClient, tenant: Tenant
) -> None:
    provider = await create_provider(
        client,
        tenant,
        name="Failing sim",
        settings={"failure_mode": "always", "failure_error": "unavailable"},
    )
    alias = f"fail-{uuid.uuid4().hex[:6]}"
    await create_model(client, tenant, provider["id"], alias)
    response = await chat(client, tenant, model=alias)
    assert response.status_code >= 400
    [span] = [span for span in exported(exporter) if span["name"] == f"chat {alias}"]
    assert span["status"]["status_code"] == "ERROR"
    assert span["attributes"]["error.type"]
