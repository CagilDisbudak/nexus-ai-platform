"""OpenTelemetry tracing shared by every NexusAI service (OBS-002, OBS-003, OBS-005, OBS-006, ADR-0040).

- `configure_tracing(service, endpoint=...)` installs a tracer provider that exports OTLP/HTTP to the collector. Without
  an endpoint, tracing is a no-op (the API's default tracer) and nothing leaves the process.
- Every span passes through `RedactingExporter` before export: attributes whose key looks sensitive (tokens,
  passwords, API keys, cookies, ...) or is configured as sensitive are replaced by `[REDACTED]`, values that look like
  credentials (bearer tokens, `sk-...`/`nx...` keys, private keys, JWTs) are masked inside any string, and long
  strings are truncated. Prompt and completion content is never recorded unless `capture_content` is on, and even then
  it is redacted the same way.
- `add_trace_ids` is a structlog processor that writes `trace_id` and `span_id` into every log line, so logs, traces,
  model usage, and tool invocations share identifiers.
- `execution_trace(execution_id)` makes every span of one agent execution (across Celery tasks, retries, and resumes)
  part of one trace whose ID is the execution's UUID: the shared identifier of OBS-006.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterable, Iterator, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

from nexus_common.redaction import REDACTED, is_sensitive_key

_MAX_ATTRIBUTE_LENGTH = 2000
# Credentials that can appear inside free text (headers, URLs, error messages).
_SECRET_PATTERNS = [
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|pk|rk|nx[a-z]{0,3})[-_][A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)=([^&\s]+)"),
    re.compile(r"(?i)(postgres(?:ql)?|amqp|redis|bolt|https?)://[^:/\s]+:[^@/\s]+@"),
]
# Attributes that may carry prompts or completions; dropped unless content capture is on.
CONTENT_ATTRIBUTES = frozenset(
    {"gen_ai.prompt", "gen_ai.completion", "gen_ai.input.messages", "gen_ai.output.messages",
     "input.value", "output.value", "langfuse.observation.input", "langfuse.observation.output"}
)  # fmt: skip


def mask_secrets(text: str) -> str:
    """Mask credentials embedded in free text."""
    for pattern in _SECRET_PATTERNS:
        if pattern.groups == 2:
            text = pattern.sub(lambda m: f"{m.group(1)}={REDACTED}", text)
        elif pattern.groups == 1 and "://" in pattern.pattern:
            text = pattern.sub(lambda m: f"{m.group(1)}://{REDACTED}@", text)
        else:
            text = pattern.sub(REDACTED, text)
    return text


@dataclass(frozen=True)
class RedactionPolicy:
    """What may leave the process in telemetry (OBS-005)."""

    sensitive_keys: frozenset[str] = frozenset()
    capture_content: bool = False
    max_length: int = _MAX_ATTRIBUTE_LENGTH

    def key_is_sensitive(self, key: str) -> bool:
        last = key.rsplit(".", 1)[-1].lower()
        return (
            is_sensitive_key(last)
            or last in self.sensitive_keys
            or key.lower() in self.sensitive_keys
        )

    def value(self, key: str, value: Any) -> Any | None:
        """The exportable value of an attribute, or None to drop it."""
        if key in CONTENT_ATTRIBUTES and not self.capture_content:
            return None
        last = key.rsplit(".", 1)[-1].lower()
        if last in self.sensitive_keys or key.lower() in self.sensitive_keys:
            return REDACTED
        # Name patterns (token, secret, ...) protect text; counts such as `gen_ai.usage.input_tokens` stay numbers.
        if self.key_is_sensitive(key) and not isinstance(value, (bool, int, float)):
            return REDACTED
        if isinstance(value, str):
            masked = mask_secrets(value)
            return masked if len(masked) <= self.max_length else masked[: self.max_length] + "…"
        if isinstance(value, (list, tuple)):
            return type(value)(self.value(key, item) for item in value)
        return value

    def attributes(self, attributes: Mapping[str, Any] | None) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in (attributes or {}).items():
            cleaned = self.value(key, value)
            if cleaned is not None:
                result[key] = cleaned
        return result


class _RedactedSpan(ReadableSpan):
    """A read-only copy of a span with redacted attributes, events, and status."""

    def __init__(self, span: ReadableSpan, policy: RedactionPolicy) -> None:
        from opentelemetry.sdk.trace import Event
        from opentelemetry.trace import Status

        events = [
            Event(event.name, policy.attributes(event.attributes), event.timestamp)
            for event in span.events
        ]
        status = span.status
        if status.description:
            status = Status(
                status.status_code, mask_secrets(status.description)[: policy.max_length]
            )
        super().__init__(
            name=span.name,
            context=span.context,
            parent=span.parent,
            resource=span.resource,
            attributes=policy.attributes(span.attributes),
            events=events,
            links=span.links,
            kind=span.kind,
            status=status,
            start_time=span.start_time,
            end_time=span.end_time,
            instrumentation_scope=span.instrumentation_scope,
        )


class RedactingExporter(SpanExporter):
    """Redacts every span before handing it to the real exporter."""

    def __init__(self, inner: SpanExporter, policy: RedactionPolicy) -> None:
        self.inner = inner
        self.policy = policy

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.inner.export([_RedactedSpan(span, self.policy) for span in spans])

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


@dataclass
class TelemetryState:
    configured: bool = False
    provider: TracerProvider | None = None
    policy: RedactionPolicy = field(default_factory=RedactionPolicy)


_STATE = TelemetryState()


def policy() -> RedactionPolicy:
    return _STATE.policy


def configure_tracing(
    service: str,
    *,
    endpoint: str | None,
    environment: str = "development",
    sensitive_keys: Iterable[str] = (),
    capture_content: bool = False,
    exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Install the tracer provider once per process; returns None when tracing is off."""
    _STATE.policy = RedactionPolicy(
        sensitive_keys=frozenset(key.strip().lower() for key in sensitive_keys if key.strip()),
        capture_content=capture_content,
    )
    if _STATE.configured:
        return _STATE.provider
    _STATE.configured = True
    if not endpoint and exporter is None:
        return None
    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces", timeout=5)  # type: ignore[union-attr]
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": service,
                "service.namespace": "nexusai",
                "deployment.environment": environment,
            }
        )
    )
    provider.add_span_processor(BatchSpanProcessor(RedactingExporter(exporter, _STATE.policy)))
    trace.set_tracer_provider(provider)
    _STATE.provider = provider
    return provider


def reset_for_tests() -> None:
    _STATE.configured = False
    _STATE.provider = None
    _STATE.policy = RedactionPolicy()


def tracer(name: str = "nexusai") -> trace.Tracer:
    return trace.get_tracer(name)


def add_trace_ids(
    _logger: Any, _method: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: the current trace and span IDs (when a span is recording)."""
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        event.setdefault("trace_id", format(context.trace_id, "032x"))
        event.setdefault("span_id", format(context.span_id, "016x"))
    return event


def trace_id_of(execution_id: uuid.UUID) -> int:
    """The trace ID of an agent execution: its UUID as a 128-bit integer (hex-identical to the UUID)."""
    return execution_id.int


@contextmanager
def execution_trace(execution_id: uuid.UUID) -> Iterator[None]:
    """Make spans started inside this block children of the execution's trace (OBS-006)."""
    parent = SpanContext(
        trace_id=trace_id_of(execution_id),
        span_id=(execution_id.int & ((1 << 64) - 1)) or 1,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    token = otel_context.attach(trace.set_span_in_context(NonRecordingSpan(parent)))
    try:
        yield
    finally:
        otel_context.detach(token)


def current_trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


@dataclass(frozen=True)
class TelemetryEnv:
    """Telemetry settings shared by every service (one set of variables for the whole platform)."""

    endpoint: str | None
    sensitive_keys: tuple[str, ...]
    capture_content: bool

    @classmethod
    def from_environment(cls) -> TelemetryEnv:
        endpoint = os.environ.get("NEXUS_OTEL_ENDPOINT", "").strip() or None
        keys = tuple(
            key.strip()
            for key in os.environ.get("NEXUS_TELEMETRY_SENSITIVE_KEYS", "").split(",")
            if key.strip()
        )
        capture = os.environ.get("NEXUS_TELEMETRY_CAPTURE_CONTENT", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        return cls(endpoint, keys, capture)
