"""Model-call telemetry of the LLM gateway (OBS-002, ADR-0040, ADR-0041).

Every finished call (success, error, or denial after routing) is recorded once, in `ModelService._finalize`:

- Prometheus: requests, tokens, cost, latency, and time to first token by provider kind, model alias, and status.
  Labels never carry tenant identifiers, prompts, or user data.
- A span `chat <alias>` with OpenTelemetry GenAI attributes and Langfuse's observation attributes, so the collector can
  forward it to Langfuse as a *generation* (model, usage, cost, latency). Calls made for an agent execution carry the
  execution ID as `langfuse.session.id` and, through W3C trace context, belong to the execution's trace. Prompts and
  completions are not attached (OBS-005).
"""

from __future__ import annotations

import time
from decimal import Decimal

from prometheus_client import Counter, Histogram

from nexus_common.telemetry import tracer
from nexus_service.observability import LATENCY_BUCKETS

LLM_REQUESTS = Counter(
    "nexus_llm_requests_total",
    "Model calls through the gateway by provider kind, model alias, and outcome.",
    ["provider", "model", "status"],
)
LLM_TOKENS = Counter(
    "nexus_llm_tokens_total",
    "Tokens processed by the gateway (direction: input or output).",
    ["provider", "model", "direction"],
)
LLM_COST = Counter(
    "nexus_llm_cost_usd_total",
    "Cost recorded by the gateway in USD (provider prices or labeled operational estimates).",
    ["provider", "model"],
)
LLM_LATENCY = Histogram(
    "nexus_llm_request_duration_seconds",
    "End-to-end model call duration, including retries and fallbacks.",
    ["provider", "model", "status"],
    buckets=LATENCY_BUCKETS,
)
LLM_TTFT = Histogram(
    "nexus_llm_time_to_first_token_seconds",
    "Time to the first streamed token.",
    ["provider", "model"],
    buckets=LATENCY_BUCKETS,
)
LLM_FALLBACKS = Counter(
    "nexus_llm_fallbacks_total", "Calls answered by a fallback model.", ["provider", "model"]
)
LLM_ATTEMPTS = Counter(
    "nexus_llm_attempts_total", "Provider attempts including retries.", ["provider", "model"]
)


def record_call(
    *,
    provider: str | None,
    model: str | None,
    provider_model: str | None,
    status: str,
    error_type: str | None,
    input_tokens: int,
    output_tokens: int,
    cost: Decimal,
    latency_ms: int,
    ttft_ms: int | None,
    attempts: int,
    fallback_from: str | None,
    streamed: bool,
    simulated: bool,
    execution_id: str | None,
    acting_service: str | None,
    correlation_id: str,
) -> None:
    provider_label, model_label = provider or "none", model or "none"
    LLM_REQUESTS.labels(provider_label, model_label, status).inc()
    LLM_LATENCY.labels(provider_label, model_label, status).observe(latency_ms / 1000)
    if input_tokens:
        LLM_TOKENS.labels(provider_label, model_label, "input").inc(input_tokens)
    if output_tokens:
        LLM_TOKENS.labels(provider_label, model_label, "output").inc(output_tokens)
    if cost:
        LLM_COST.labels(provider_label, model_label).inc(float(cost))
    if ttft_ms is not None:
        LLM_TTFT.labels(provider_label, model_label).observe(ttft_ms / 1000)
    if fallback_from:
        LLM_FALLBACKS.labels(provider_label, model_label).inc()
    if attempts:
        LLM_ATTEMPTS.labels(provider_label, model_label).inc(attempts)

    end = time.time_ns()
    attributes: dict[str, str | int | float | bool] = {
        "gen_ai.operation.name": "chat",
        "gen_ai.system": provider_label,
        "gen_ai.request.model": model_label,
        "gen_ai.response.model": provider_model or model_label,
        "gen_ai.usage.input_tokens": input_tokens,
        "gen_ai.usage.output_tokens": output_tokens,
        "langfuse.observation.type": "generation",
        "langfuse.observation.model.name": provider_model or model_label,
        "langfuse.observation.usage_details": (
            f'{{"input": {input_tokens}, "output": {output_tokens}}}'
        ),
        "langfuse.observation.cost_details": f'{{"total": {float(cost)}}}',
        "nexus.llm.status": status,
        "nexus.llm.cost_usd": float(cost),
        "nexus.llm.latency_ms": latency_ms,
        "nexus.llm.attempts": attempts,
        "nexus.llm.streamed": streamed,
        "nexus.llm.simulated": simulated,
        "nexus.correlation_id": correlation_id,
    }
    if ttft_ms is not None:
        attributes["nexus.llm.time_to_first_token_ms"] = ttft_ms
    if fallback_from:
        attributes["nexus.llm.fallback_from"] = fallback_from
    if error_type:
        attributes["error.type"] = error_type
    if execution_id:
        attributes["nexus.execution_id"] = execution_id
        attributes["langfuse.session.id"] = execution_id
    if acting_service:
        attributes["nexus.acting_service"] = acting_service
    span = tracer("nexus.gateway").start_span(
        f"chat {model_label}", start_time=end - latency_ms * 1_000_000, attributes=attributes
    )
    if error_type:
        from opentelemetry.trace import Status, StatusCode

        span.set_status(Status(StatusCode.ERROR, error_type))
    span.end(end_time=end)
