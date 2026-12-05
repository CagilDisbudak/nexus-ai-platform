# ADR-0004: Flowable for business processes and its contract with LangGraph

- Status: Accepted
- Date: 2026-12-05

## Context

Organizations need long-running processes with human tasks, group assignment, business timers, escalation,
and compensation, modeled in a standard notation that business stakeholders can read (BPMN 2.0). These
processes may run for days and must survive restarts. Agentic reasoning, by contrast, is short-lived and
model-driven.

## Decision

Use **Flowable** embedded in a **Spring Boot** `workflow-bridge` service (enterprise profile) with its own
PostgreSQL database. Responsibilities are split:

| Concern | Engine |
|---|---|
| BPMN lifecycle, human tasks, timers, escalation, compensation, process variables | Flowable |
| Agent reasoning graphs, tool calling, checkpoints, model interaction | LangGraph (agent engine) |

**Integration contract (detailed in Phase 8):** Flowable invokes agents through **external worker tasks**:
a Python worker authenticated with a service account fetches and locks jobs via Flowable's external worker
REST API, starts an agent execution with an idempotency key derived from the process instance and activity
IDs, and completes or fails the job with structured results. Approvals inside BPMN use the same NexusAI
approval service as direct agent execution, so policy is enforced in one place.

## Alternatives

- **Model business processes in LangGraph:** no BPMN, no business timers or human-task semantics.
- **Camunda 8:** strong BPMN engine, but its licensing for production use changed in recent versions; Flowable
  remains Apache-2.0.
- **Temporal:** code-first workflows without BPMN visibility for business stakeholders.

## Consequences

- Business processes are visualized with bpmn-js and survive restarts via Flowable's transactional store.
- The Java service is isolated in the enterprise profile, so the default installation needs no JVM.

## Trade-offs

- A JVM service increases memory usage (~0.5–1 GB) and adds a second runtime to maintain.
- Cross-engine flows require careful idempotency; mitigated by deterministic idempotency keys.

## Current implementation status

Planned for Phase 8. No local JDK is installed on the development machine; the service will be built in
containers.
