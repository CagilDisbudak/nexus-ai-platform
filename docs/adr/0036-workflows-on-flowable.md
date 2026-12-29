# ADR-0036: Visual workflows compiled to BPMN and run on Flowable

- Status: Accepted
- Date: 2026-12-07

## Context

Phase 8 needs visual workflows (WF-001 to WF-004) and BPMN business processes (BPM-001 to BPM-004):

- a React Flow editor with 21 node types;
- versioning and optimistic locking;
- human approvals, error handling, and retries;
- long-running runs that survive restarts of every service.

ADR-0004 assigns business processes to Flowable and agent orchestration to LangGraph. Running a second workflow
engine in Python next to Flowable would give two sources of truth for process state.

## Decision

**One engine.** Visual workflows are graph JSON. The control plane validates the graph, compiles it to BPMN 2.0
(`workflows/bpmn.py`), and deploys it to Flowable in the `workflow-bridge` service:

- Spring Boot 4.1 with Flowable 8.0, using its process REST and external-job REST APIs only (Spring Boot 3.5 with
  Flowable 7.2 until 2026-12-29).
- Its own database, `nexus_flowable`.
- A constant-time service-token filter. Only the control plane and the workflow worker hold tokens.
- The Flowable tenant ID is the workspace ID.

**Compilation.** Generated gateway expressions use fixed templates over variables that a worker sets. User text never
becomes a JUEL expression.

| Node | BPMN |
|---|---|
| Work nodes (LLM, Agent, Supervisor, RAG, MCP Tool, HTTP Request, Transform, Notification, Code Analysis, Sandbox Execution, Evaluation) | External-worker service task, topic `nexus.<type>` |
| Condition | Worker task sets `<node>_result`; exclusive gateway on `true`/`false` |
| Switch | Worker task sets `<node>_branch`; exclusive gateway per case ID (`[a-z0-9_]`) |
| Parallel / Join | Parallel gateways |
| Delay | Timer catch event (ISO-8601 duration) |
| Subworkflow | Call activity on the published process key |
| Error Handler | Boundary error event (`nexus_error`) on the source task |
| Human Approval | Worker task creates a NexusAI approval; message catch `approval_<node>`; gateway on `<node>_decision` |

**Expressions.** Conditions, switch cases, and Transform assignments use a constrained language
(`nexus_common/expressions.py`). It is parsed with Python's `ast` module, and evaluation walks an allowlist:

- literals, variables, and dotted access;
- comparison, boolean, and arithmetic operators, and membership;
- 16 pure functions.

There is no `eval`, no attribute calls, and no names starting with an underscore. Limits: 1,000 characters, 200 nodes,
depth 30, and values up to 10,000.

**Definitions and runs.** Both live in `nexus_control`:

- **Definitions:** `revision` gives optimistic locking (409 `revision_conflict`). Publishing creates an immutable
  `WorkflowVersion` with its BPMN, checksum, and required permissions.
- **Runs:**
  - Idempotent by key and input fingerprint. The process business key is the run ID, so a retried start finds the
    existing instance.
  - Starting needs `workflow:execute` plus every permission the version's nodes need.
  - A run stores its starter's session or API key.

**The worker.** `services/workflow-worker` (`nexus_workflows`, own database `nexus_workflows`) acquires external jobs
for every topic and runs the node handler.

- **Credentials.** For every job, the worker asks the control plane for a fresh delegation bound to the starter's
  credential (`/internal/v1/workflow-runs/{id}/delegation`, 15 minutes). Platform calls then pass the same
  permission, approval, budget, and data-classification checks as the starter's own calls. A revoked session or key,
  or a cancelled run, stops the run.
- **Crash safety (BPM-004).**
  1. Each job's outcome is recorded in `job_records` before the job is completed in Flowable.
  2. A redelivered job with a recorded success is completed from the record; the node does not run again.
  3. Handlers that start long work persist the external ID first (agent execution, sandbox, evaluation run, approval)
     and reuse it.
  4. External writes carry the idempotency key `workflow:{run}:{node}`.
- **Waiting.** A pending hub approval, or an agent waiting for one, fails the job with a retry timeout without
  spending an attempt (`Wait`).
- **Retries and errors.**
  - Retryable errors follow the node's retry policy with exponential backoff and jitter. External writes (MCP Tool,
    HTTP Request) never retry automatically.
  - A final error takes the node's error edge (BPMN error) when there is one. Otherwise the saga compensates
    (ADR-0038) and the run is reported failed.
- **Human Approval.** The node creates the approval through `/internal/v1/approvals` with the run's delegation. The
  decision is correlated into the waiting message event exactly once: through Kafka events (ADR-0037), with a polling
  sweep that also reconciles missed events. Rejection, changes requested, expiry, and cancellation take the rejected
  path.
- **HTTP Request.** Off unless the `workflow_http_requests` flag is on (ADR-0039). Only absolute `https` URLs
  without credentials are allowed, and every resolved address must be public (SSRF guard). Responses are capped.

## Alternatives

- **A Python workflow interpreter (or LangGraph for business processes):** a second process engine, against
  ADR-0004. Timers, call activities, and durable waits would have to be rebuilt.
- **Flowable Java delegates calling NexusAI:** business logic in Java, and credentials held in the engine. External
  workers keep node logic and credentials in Python, behind the platform's normal authorization.
- **Camunda 8 / Zeebe:** heavier to operate, and its licensing does not fit the self-hosted MIT platform.

## Consequences

- Process state, timers, and waits survive restarts because they live in Flowable's database.
- Every node runs with the starter's permissions; a workflow cannot do what its starter could not.
- Long unattended runs should be started with an API key: a session that is signed out stops the run.

## Trade-offs

- External jobs are polled (1 s idle interval), which adds up to a second of latency per node.
- The bridge needs about 400–600 MB of memory. It is part of the enterprise Compose profile only.
- With `async-executor` on, the next job appears asynchronously after a completion; the worker simply polls again.

## Current implementation status

Implemented in Phase 8:

- Control plane `nexus_control/workflows/`: the catalog of 21 node types, validation, the BPMN compiler, 5 templates,
  models, services, the bridge client, views, and the internal worker endpoints.
- `services/workflow-bridge`.
- `services/workflow-worker`: handlers, engine, events, dead-letter API, and migration.

Tests:

- `test_expressions.py`, `test_workflow_graphs.py`, and `test_workflows_api.py` (control plane).
- The worker's `test_engine.py`, `test_handlers.py`, and `test_events.py`, against real PostgreSQL. Flowable,
  the control plane, and the services are replaced at their HTTP contracts.
- The live verification against the real bridge is recorded in TASKS.md.
