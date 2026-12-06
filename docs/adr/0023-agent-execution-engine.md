# ADR-0023: Agent execution engine: graph, checkpoints, tools, and recovery

- Status: Accepted
- Date: 2026-12-06

## Context

Phase 4 needs multi-agent executions (Supervisor → Research with RAG) that:

- run in background workers and survive a killed worker without repeating side effects;
- enforce iteration limits, deadlines, budgets, cancellation, and pause;
- check tool permissions on every call;
- stream a timeline to the dashboard in real time.

ADR-0003 chose LangGraph and anticipated LangChain inside nodes. This ADR records how the engine is built.

## Decision

**Graph.** Each execution is a LangGraph `StateGraph` with two nodes, `model` and `tools`, and a conditional
edge that loops until the model answers without tool calls.

- State: the message list (appended), the iteration count, and the schema-correction count.
- Checkpoints use `AsyncPostgresSaver` (langgraph-checkpoint-postgres) in `nexus_agents`. The thread ID is
  the execution ID.
- Resuming calls `ainvoke(None)`, which re-runs only the node that had not finished.
- LangChain is not used. Models are reached through the NexusAI LLM gateway's OpenAI-compatible endpoint
  (ADR-0015), which already provides routing, retries, budgets, and labeling. Tools are NexusAI functions,
  not LangChain tools.

**Lifecycle.** `CREATED → QUEUED → RUNNING ⇄ WAITING_FOR_TOOL`, with `PAUSED`, `RETRYING`, and the terminal
states `COMPLETED`, `FAILED`, `CANCELLED`, and `TIMED_OUT` (AGT-003).

- Transitions are checked against a table (`lifecycle.py`). Invalid ones are rejected with `409`.
- `FAILED → QUEUED` is allowed only through an explicit retry.
- Every transition writes a timeline event. Terminal transitions also write an audit event, in the same
  transaction.

**Workers and recovery.**

- *Queueing:* executions are queued on RabbitMQ (`agents.execute`, dead letters to `agents.dead`). Workers
  use `acks_late`.
- *Claiming:* a worker claims an execution under a row lock.
  - `QUEUED` moves to `RUNNING`.
  - A `RUNNING` execution whose heartbeat (every 15 s) is older than `stale_execution_seconds` (120) is
    taken over through `RETRYING → RUNNING`, with a `resumed` event.
  - Anything else is left alone, so a redelivered message never runs an execution twice.
- *Sweeper:* the API process runs a sweeper every 30 seconds. It re-enqueues stale root executions and
  queued executions whose message was lost, times out overdue queued or paused executions, and purges
  expired memory.

**Sub-agents.** `delegate_to_agent` creates a child execution whose ID is a UUIDv5 of the parent's tool
invocation ID, then runs it inline in the same worker.

- Calls from one model turn run in parallel (`asyncio.gather`).
- A resumed parent finds the same child and resumes it from its own checkpoint.
- Depth is limited by `max_delegation_depth` (2). Sub-agents must be declared in the parent's configuration
  and must exist in the same workspace.

**Tools.** Five built-in tools: `knowledge_search`, `delegate_to_agent`, `recall_memory`, `propose_memory`,
and `create_report`. MCP tools arrive in Phase 5. Every call:

1. Is keyed by `(execution, call key)`. The call key combines the iteration, the position, and a hash of the
   tool call. A recorded completed call is replayed, not executed again.
2. Has its arguments validated against the tool's JSON Schema.
3. Must be one of the agent's effective tools. The model is only offered those, and anything else is
   `denied`.
4. Is re-authorized with the execution's delegation token for the tool's permission (ADR-0022). Denials are
   audited.
5. Is recorded with its result. Side-effecting tools write their effect with the invocation ID as the key, for
   example the artifact ID or the child execution ID, so a crash between the effect and the checkpoint cannot
   duplicate it. Side effects are audited as `agent.tool_invoked`.

**Controls.** Before each model call the engine checks:

- cancellation of the execution or its root;
- the deadline;
- a pause request (the root pauses between steps);
- the root's token and cost budgets. Usage is added to both the execution and its root.

It also enforces `max_iterations`. Each stop has a structured error code: `iteration_limit`,
`deadline_exceeded`, `budget_exceeded` (the message names the token or cost budget), or `cancelled`. Gateway problems map
to failure codes; retryable ones are retried with jittered backoff.

**Output schema.** If an agent declares `output_schema`, the final answer must be JSON that validates
against it. The model gets one correction turn, then the execution fails with `output_schema_violation`.

**Submission.**

- `POST /api/v1/agents/executions` accepts an `Idempotency-Key`, unique per organization and principal.
  - The same key with the same payload returns the original execution (`200`, `Idempotent-Replay: true`).
  - A different payload returns `409`.
- The caller needs `agent:execute` and `model:invoke`.
- The execution pins the agent version and a snapshot of its skills.

**Timeline.** Events are rows in `execution_events`. `GET /{id}/events` returns them as JSON.
`GET /{id}/stream` serves them as Server-Sent Events (keep-alive comments, an `end` event, and resume with
`Last-Event-ID`).

- Parallel sub-agents insert events in concurrent transactions that commit out of ID order. Each row
  therefore stores its transaction ID (`pg_current_xact_id()`).
- The stream reads only transactions older than every transaction still in progress
  (`pg_snapshot_xmin(pg_current_snapshot())`), ordered by `(tx_id, id)`. The SSE event ID is that pair, as an
  opaque string.
- No event is skipped even when commits arrive out of order. Once the tree is finished, a final read drains
  everything visible.

## Alternatives

- **LangChain agents/tools:** another abstraction over a gateway that already speaks the OpenAI format, and
  less control over idempotency keys and permission checks.
- **Running sub-agents as separate queued jobs:** better isolation and scaling, but the parent would have to
  wait for a job it does not control, and deadlocks are possible with few workers. Inline runs keep the tree
  in one place. Queued children can be introduced when sandboxed tools arrive (Phase 6).
- **Redis pub/sub for the timeline:** lower latency, but events must be durable for replay anyway. Polling
  the table every 0.5 s keeps one source of truth. Redis fan-out can be added in front of it if
  connection counts require.
- **ID-only SSE cursor:** simple, but loses events that commit late.

## Consequences

- A killed worker costs at most the node that was running: model calls may be repeated, completed tool calls
  never are.
- Each open stream polls PostgreSQL twice per second. The snapshot horizon is cluster-wide, so a long write
  transaction in another database on the same server delays (never loses) timeline events.
- Executions hold no database transaction while waiting for models or tools.

## Trade-offs

- Takeover after a crash waits for `stale_execution_seconds` plus up to one sweep interval (about 2.5
  minutes by default). Shorter values risk taking over executions that are only slow.
- Inline sub-agents share their parent's worker slot. A deep tree occupies one worker for its whole run.

## Current implementation status

Implemented in Phase 4: `services/agent-engine/src/nexus_agents/` (`engine.py`, `tools.py`, `runtime.py`,
`lifecycle.py`, `executions.py`, `api/executions.py`, `main.py`). Tests cover the multi-agent run, parallel
delegations, idempotency, crash and resume without repeated side effects, every limit, cancellation, pause,
resume, retry, tool denial, output schemas, the SSE stream (including out-of-order commits), and tenant
isolation. A live run on a local model with the worker container killed mid-run is recorded in ROADMAP.md.
