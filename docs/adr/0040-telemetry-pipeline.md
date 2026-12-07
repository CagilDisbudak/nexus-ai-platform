# ADR-0040: Telemetry pipeline — OpenTelemetry traces, Prometheus metrics, redaction

- Status: Accepted
- Date: 2026-12-07

## Context

OBS-002 to OBS-006 ask for:

- distributed traces, metrics, and dashboards;
- one shared identifier per agent execution across logs, tool invocations, model usage, and traces;
- telemetry that never carries secrets, confidential prompts, or personal data.

NexusAI has seven Python services, two of which also run Celery workers, plus a Spring Boot bridge.

## Decision

**Tracing.** `nexus_common.telemetry` installs an OTLP/HTTP tracer provider when `NEXUS_OTEL_ENDPOINT` is set;
without it, tracing is off.

- FastAPI services are instrumented through `nexus_service.observability.setup_observability`: FastAPI, httpx (W3C
  trace context propagation), and SQLAlchemy (statements without parameters).
- Celery workers use `setup_worker_tracing`.
- The control plane traces Django, psycopg, and httpx; tracing starts in each Gunicorn worker after the fork.
- Every structlog line carries `trace_id` and `span_id`.

**One identifier per execution (OBS-006).** Every Celery task of an agent execution (first run, resumes after
approvals, retries) runs inside `execution_trace(execution_id)`, so the trace ID is the execution's UUID. Calls the
execution makes join this trace through context propagation: the gateway, the knowledge engine, the hub, and the
control plane. The gateway also records the execution ID as `langfuse.session.id`, and the existing correlation ID is
set on every server span.

**Redaction (OBS-005).** Spans are redacted in the service, before export, by `RedactingExporter`:

- String attributes, event attributes, and status messages are redacted when their key looks sensitive (token,
  secret, password, API key, cookie, credential, private key) or is configured in `NEXUS_TELEMETRY_SENSITIVE_KEYS`.
  Numbers stay, so token counts are kept.
- Credentials embedded in free text are masked: bearer tokens, `sk-`/`nx…` keys, JWTs, private keys, `key=value`
  secrets, and passwords in URLs.
- Prompt and completion attributes are dropped unless `NEXUS_TELEMETRY_CAPTURE_CONTENT=true`.

The collector applies a second pass: it deletes credential headers and runs the `redaction` processor with the same
patterns.

**Metrics.** Every service serves `GET /metrics` (Prometheus text format) on the internal network; the edge does not
route it.

- HTTP request counts and latency histograms are labeled by route template, never the raw path.
- Work done in the API process is measured in process: model calls, tokens, cost, latency, and time to first token in
  the gateway; retrieval by strategy and Qdrant latency in the knowledge engine; workflow jobs and Kafka consumer lag in
  the workflow worker.
- Work done in Celery workers is counted from PostgreSQL, the source of truth (`nexus_service.db_metrics`):
  executions, tool calls, durations, and ingestion backlog.
- The control plane uses Prometheus multiprocess mode across its Gunicorn workers.
- Infrastructure metrics come from postgres-exporter (read-only `pg_monitor` role), the RabbitMQ Prometheus plugin
  (queue depth, consumers), Qdrant, and the collector.
- Labels never contain tenant identifiers or user data.

## Alternatives

- **Vendor SDKs (Langfuse or LangSmith clients) in every service:** couples services to one backend. OpenTelemetry
  keeps backends swappable behind the collector.
- **Redaction only in the collector:** secrets would leave the process. Redacting in the service is the primary
  control; the collector pass is defense in depth.

## Consequences and trade-offs

- **Trace shape.** An execution's trace has no single root span because every task attaches to a synthetic parent
  derived from the execution ID. Jaeger shows the spans grouped under the trace.
- **Metric freshness.** Worker-side counts are as fresh as the database refresh interval (15 seconds).
