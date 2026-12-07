# ADR-0041: AI observability with self-hosted Langfuse (LangSmith optional)

- Status: Accepted
- Date: 2026-12-07

## Context

OBS-001 makes self-hosted Langfuse the default AI observability backend. LangSmith is optional, and neither may be
required to run NexusAI.

## Decision

- **Deployment.** Langfuse 4.94 (web and worker) runs in the `observability` Compose profile with:
  - its own PostgreSQL database `nexus_langfuse`;
  - ClickHouse 26.9;
  - a dedicated Redis with `noeviction` (its queues);
  - the existing SeaweedFS S3 (bucket `langfuse`, created idempotently).
- **Headless initialization** creates one organization and project, an API key pair, and an admin user from `.env`;
  sign-up is disabled.
- **Ingestion.** Services do not call Langfuse. The collector forwards spans to Langfuse's OTLP endpoint in a separate
  pipeline that keeps only AI observations:
  - agent execution runs;
  - model generations (`langfuse.observation.type=generation`, with GenAI model, usage, and cost attributes);
  - tool calls and retrievals.
- **LangSmith** is an optional collector exporter (`otel-collector.langsmith.yaml`), not verified against a live
  account.

## Consequences

- Execution, model, tool, and retrieval observations appear in Langfuse under the execution's trace and session.
- No prompts or completions are sent by default (ADR-0040).

## Trade-offs

- The profile adds about 4.5 GB of memory: ClickHouse, Langfuse web (Node heap raised to 1.25 GB), and the worker.
  On the 12 GB development VM it runs with the core profile, not together with the enterprise profile.
- Langfuse 4 runs in events-only mode: traces are read through the v2 observations API or the UI.
