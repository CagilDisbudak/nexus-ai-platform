# ADR-0038: Saga compensation for workflow runs

- Status: Accepted
- Date: 2026-12-07

## Context

DIST-007 asks for compensation when a multi-step workflow fails after earlier steps changed state, and for honest
reporting of effects that cannot be undone. Phase 8 acceptance criterion 3 requires that saga failures trigger the
documented compensations.

A workflow run touches several services. Each owns its data and has no shared transaction with the others.

## Decision

Handlers record a compensation entry for every effect they start. Entries go into `saga_steps` in the worker's
database, in the same transaction as the job outcome.

| Entry kind | Recorded by | Compensation |
|---|---|---|
| `cancel_execution` | Agent and Supervisor nodes (execution created) | `POST /api/v1/agents/executions/{id}/cancel` |
| `destroy_sandbox` | Sandbox Execution (sandbox created) | `DELETE /api/v1/sandboxes/{id}` |
| `cancel_evaluation` | Evaluation (run created) | `POST /api/v1/knowledge/evaluations/runs/{id}/cancel` |
| `cancel_approval` | Human Approval (approval created) | `POST /internal/v1/approvals/{id}/cancel` |
| `irreversible` | MCP Tool calls classified other than `read_only`; HTTP Request calls other than GET | Never undone; reported |

**When compensation runs.**

1. A node fails finally and has no error edge. The worker compensates every recorded entry of the run in reverse
   order, then reports the run `failed` to the control plane with the node, the error, and the list of
   compensations.
2. An Error Handler node with action `compensate`. The run continues on the handler's path.

**Outcomes.** Each entry ends in one of these states:

- `compensated`: undone, or nothing was left to undo (already finished: 404/409).
- `compensation_failed`: the reason is stored and reported.
- `irreversible_reported`: the effect cannot be undone and is reported as such.

Compensations use the run's delegation, so they need the same permissions as the original call. Approval
cancellation uses the worker's service identity.

## Alternatives

- **BPMN compensation events in Flowable:** the compensating calls would need credentials in the engine, and the
  compensation handlers would be part of every generated process. The worker already holds the delegation and the
  service clients.
- **Two-phase commit across services:** not available across the independent databases and external systems
  involved.

## Consequences

- Failed runs leave no running agent executions, sandboxes, evaluation runs, or open approval requests behind.
- Users see exactly which external effects happened and could not be undone.

## Trade-offs

- External writes are not undone automatically: their semantics belong to the external system. They are reported,
  and their approvals and audit records remain.
- A compensation call that fails is reported but not retried automatically.

## Current implementation status

Implemented in Phase 8 in `nexus_workflows/engine.py` (`compensate`, `_fail_run`) and `handlers.py` (the entries).

Tests in `test_engine.py`:

- reverse-order compensation with an already finished execution;
- reporting of irreversible tool effects;
- the Error Handler `compensate` action destroying a sandbox.
