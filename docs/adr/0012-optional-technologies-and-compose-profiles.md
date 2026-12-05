# ADR-0012: Optional technologies and Compose profiles

- Status: Accepted
- Date: 2026-12-05

## Context

The brief lists many technologies (Kafka, Elasticsearch, Neo4j, Flowable, Langfuse, AWS services). Running
all of them by default would require far more memory than a typical laptop allocates to Docker and would
make the default installation fragile. The default installation must work without cloud accounts or paid
keys (PRD-002).

## Decision

Group services into Docker Compose profiles:

| Profile | Contents | Rationale |
|---|---|---|
| core (no profile flag) | edge, dashboard, control plane, PostgreSQL, Redis; later LLM gateway, knowledge engine and worker, RabbitMQ, Qdrant, agent engine, MCP hub and demo server, sandbox runner | Minimum for a full end-to-end demonstration |
| `enterprise` | Kafka, Elasticsearch, Neo4j, workflow bridge (Flowable), extra workers | Advanced retrieval, durable events, BPMN |
| `observability` | OpenTelemetry Collector, Prometheus, Grafana, Langfuse and its dependencies | Optional telemetry stack |
| `cloud` | Configuration for AWS integrations (no automatic provisioning) | Explicitly authorized cloud use |

Code paths that depend on an optional technology degrade explicitly: features are hidden or report
"not configured" instead of failing silently, and the core profile remains fully functional. A profile only
lists services that exist.

## Alternatives

- **Everything always on:** simplest documentation, unusable on modest hardware.
- **Separate Compose files per profile:** profiles in one file keep shared configuration in one place.

## Consequences

- Hybrid search, GraphRAG, Kafka events, and BPMN demonstrations require the enterprise profile; this is
  documented in each demo.

## Trade-offs

- Feature availability varies by profile, so the UI and API expose a capabilities endpoint (Phase 2+).

## Current implementation status

Phase 1 defines the core services only. Other profiles are added with their first service.
