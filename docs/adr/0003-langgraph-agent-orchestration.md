# ADR-0003: LangGraph for agent orchestration

- Status: Accepted
- Date: 2026-12-05

## Context

Agents need explicit, inspectable control flow: supervisor routing, parallel branches, conditional edges,
bounded loops, human-in-the-loop interrupts, durable checkpoints, resume after crashes, and replay of
read-only steps. The orchestration must enforce NexusAI's permission and budget checks deterministically.

## Decision

Use **LangGraph** (1.x) for agent graphs, with its PostgreSQL checkpointer storing state in the agent
engine's database. LangChain is used inside nodes for model, tool, and retriever abstractions. NexusAI wraps
graph execution with its own lifecycle state machine (AGT-003), policy checks before every tool call,
iteration and deadline limits, and budget reservations. Side-effecting tool calls are recorded with
idempotency keys so a resumed graph never repeats them.

## Alternatives

- **Hand-written orchestration loop:** full control, but re-implements checkpoints, interrupts, and
  parallelism.
- **CrewAI / AutoGen-style frameworks:** higher-level role abstractions with less explicit control over
  state and persistence.
- **Temporal:** excellent durability, but a second general-purpose workflow engine would overlap with
  Flowable (ADR-0004) and add operational weight.

## Consequences

- Graph structure is visible and can be rendered in the execution timeline.
- Checkpoints enable resume, retry-from-node, and attempt comparison.

## Trade-offs

- Dependence on the LangGraph API surface; isolated behind an internal execution interface to limit churn.
- Checkpoint payloads can contain sensitive data; they are tenant-scoped, encrypted where configured, and
  covered by retention policies.

## Current implementation status

Implemented in Phase 4 as described in [ADR-0023](0023-agent-execution-engine.md). LangChain turned out
to be unnecessary: models are reached through the NexusAI LLM gateway's OpenAI-compatible API and tools are
NexusAI functions. Checkpoints are tenant-scoped through their execution and are not encrypted separately;
the delegation token, the only credential an execution holds, is encrypted
([ADR-0022](0022-agent-engine-ownership-and-delegated-authorization.md)).
