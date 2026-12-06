# ADR-0028: Approval center bound to exact actions

- Status: Accepted
- Date: 2026-12-06

## Context

External and sensitive actions need explicit human approval (APR-001 to APR-006). An approval must cover exactly
the action that will run, must not be reusable, and must be decided by an authorized person other than the
requester where configured. Its history must be tamper-evident. Agents wait for approvals that can take hours,
so no worker should be blocked while they wait.

## Decision

**Ownership.** The approval center lives in the control plane (app `nexus_control.approvals`), which already owns
identity, permissions, and the audit trail. Services use an internal API. People use the public API and the
dashboard.

**Records.**

- An `ApprovalRequest` stores:
  - the canonical action and its SHA-256 hash, the tool, and the target resource;
  - the validated arguments, the expected effects, and the risk category;
  - the agent's stated reason (evidence), the execution and agent key;
  - the requester (person or service account, and the API key if one was used) and the requesting service;
  - the required permission (`approval:approve`), separation of duties, an idempotency key, and an expiry
    (default 24 hours, at most 7 days).
- Decisions are appended as `ApprovalDecision` rows: requested, approve, reject, request changes, expire,
  cancel, or consume.
- PostgreSQL triggers enforce these rules:
  - Decisions can never be updated or deleted.
  - A request's payload columns never change.
  - Its status moves only from pending to approved, rejected, changes requested, expired, or cancelled.
  - It is consumed at most once, and only while approved.
  - Every decision and consumption is also an audit event, in the same transaction.

**Binding.** The hub computes the canonical action: organization, workspace, server, tool, and arguments, as JSON
with sorted keys and no whitespace. The control plane recomputes the hash and rejects a mismatch. It also checks
that the request's arguments equal the action's arguments. Any changed argument produces a different hash and
therefore needs a new approval.

**Flow.**

1. The hub finds that a call needs approval and creates the request through `POST /internal/v1/approvals`, with
   the caller's credential.
   - The caller must hold `tool:execute_write` in the workspace.
   - The request is idempotent per idempotency key. For agents the key is the execution, the call key, and the
     hash, so a repeated step reuses the same request.
2. The hub answers `409 approval_required` with the approval ID and does not run the tool.
3. An approver decides in the dashboard:
   - Decisions are made by a signed-in person only. API keys and service accounts get
     `403 human_decision_required`; delegation tokens are not accepted on public endpoints at all.
   - The approver needs `approval:approve` in the request's workspace.
   - With separation of duties (on by default), the requester cannot decide their own request.
   - Reject and request changes require a comment.
4. The caller repeats the call with `approval_id`. The hub first consumes the approval
   (`POST /internal/v1/approvals/{id}/consume`), which runs under a row lock and checks, in this order:
   1. The credential belongs to the original requester.
   2. The requester still holds `tool:execute_write`.
   3. The request is approved, unexpired, and unused.
   4. The hash is equal.

   Only then does the tool run.
5. Failures return `409` with a code and the approver's comment: `approval_pending`, `approval_rejected`,
   `approval_changes_requested`, `approval_expired`, `approval_cancelled`, `approval_already_used`, or
   `approval_mismatch`. A changed permission returns `403`.

**Agents.**

- The agent engine records the tool call as `waiting_approval` with the approval ID, moves the execution (and its
  root, when a sub-agent waits) to `WAITING_FOR_APPROVAL`, and stops the run.
- A poller (every 5 seconds) reads the status of pending approvals through `GET /internal/v1/approvals/{id}`.
  Once one is decided, it re-queues the root, and the same tool call is sent again with the approval.
- Rejections, change requests, and expiry reach the model as tool results with the approver's comment. A
  reworded call needs a new approval.
- Time spent waiting is added back to the execution's deadline.
- If the delegation token expired during the wait, the execution is paused with `resume_required`. The requester
  resumes it, which issues a fresh delegation.
- Cancelling an execution cancels its pending approvals.

**Expiry.** Pending requests past their expiry become `expired` lazily on any read, and in bulk with the
`expire_approvals` management command. An approved request that is not consumed before its expiry is refused
with `approval_expired`.

## Alternatives

- **Approvals in the hub:** the hub would need its own notion of approvers, roles, and an immutable history,
  all of which the control plane already has.
- **Holding the worker until a decision:** simple, but it wastes workers and loses the wait on restarts.
- **Push notifications from the control plane to the agent engine:** lower latency, but it adds a dependency in
  the other direction. Polling every few seconds is adequate until domain events arrive (Phase 8).
- **Reusable approvals with a time window:** convenient, but violates APR-004.

## Consequences

- An approval authorizes exactly one execution of exactly one action, by its requester.
- **Recorded but not run:** consuming before running means a tool that fails after consumption needs a new
  approval.
- **Crash after running:** if a worker crashes after the tool ran but before it recorded the result, the retry
  gets `approval_already_used`, and the model is told not to repeat the action blindly.

## Trade-offs

- An agent continues up to 5 seconds after a decision.
- The default control plane delegation cap (3600 s) limits how long an agent can wait without a resume. It is
  configurable (`NEXUS_DELEGATION_MAX_TTL_SECONDS`, and `NEXUS_AGENTS_APPROVAL_WAIT_SECONDS` in the agent
  engine).

## Current implementation status

Implemented in Phase 5:

- Control plane: `nexus_control/approvals`, including the triggers and the `expire_approvals` command.
- Hub: `nexus_hub/approvals.py` and `services.invoke`.
- Agent engine: `tools._call_mcp`, `main.poll_approvals`, and lifecycle changes.

Tests cover idempotent creation, hash binding, separation of duties, human-only decisions, replay, changed
arguments, wrong requesters, expiry, immutability through raw SQL, cross-tenant access, and the agent flows:
waiting, resuming, rejection, change requests, sub-agents, expired delegations, and cancellation.
