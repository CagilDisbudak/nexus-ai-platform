# ADR-0022: Agent engine data ownership and delegated authorization

- Status: Accepted
- Date: 2026-12-06

## Context

Agents run in background workers for minutes, long after the request that started them returned. While they
run they call the LLM gateway, the knowledge engine, and later the MCP hub, and each of those services must
apply the **requesting person's** permissions, data classification, and budgets (SEC-003, AGT-005). Those
services must not receive the person's access token (15-minute lifetime, never stored) or a password-like
API key. They also must not receive a service token that would let the agent engine act for anyone.

ARCHITECTURE.md §7 originally placed agent definitions in the control plane database. In practice the agent
engine validates every configuration against its own tool catalog, skill versions, and memory, and executes
it. Keeping definitions in another service would mean a cross-service read on every execution and a
distributed transaction for "create version, then use it".

## Decision

**Data ownership.** The agent engine owns `nexus_agents`: agents and their immutable versions, skills and
their versions, executions, execution events, tool invocations, artifacts, idempotency records, long-term
memory, the outbox, and the LangGraph checkpoint tables. The control plane stays the authority for identity,
membership, roles, and permissions, and receives audit events through the outbox (ADR-0014).

**Delegation tokens.** When an execution is submitted, the agent engine forwards the caller's credential to
the control plane's internal `POST /internal/v1/delegations`, authenticated with its service token:

- Only services listed in `NEXUS_DELEGATION_SERVICES` (default `agent-engine`) may request delegations. A
  delegation token cannot be used to request another delegation.
- The control plane issues an RS256 JWT with `typ=delegation` and audience `<issuer>:delegation`.
  - Claims: subject, session ID or API key ID, organization, workspace, scopes, acting service (`act`),
    reference (the execution ID), `jti`, and expiry.
  - The TTL is the execution timeout plus 5 minutes, capped by `NEXUS_DELEGATION_MAX_TTL_SECONDS` (3600).
- Requested scopes must already be held by the caller in that workspace (`scope_not_held` otherwise). The
  agent engine requests only what the agent tree needs: `model:invoke` plus the permissions of every tool in
  the agent and its sub-agents, intersected with the caller's permissions.
- The issuance is audited as `delegation.issued`.

**Using a delegation.** The agent engine stores the token encrypted with AES-256-GCM. The associated data
binds the ciphertext to the execution ID, and the key is `NEXUS_AGENTS_ENCRYPTION_KEY`. Workers send the
token as a bearer credential to the gateway and the knowledge engine, and use it for their own per-tool
checks. The control plane's `/internal/v1/authorize` accepts it and:

- Re-validates the underlying session or API key on every call, so a logout, revoked session, or revoked API
  key stops a running agent. The control plane answers `session_revoked`, and the execution fails with
  `delegation_revoked`.
- Grants `scopes ∩ the user's current permissions`. Removing a role takes effect immediately.
- Works only in the bound organization and workspace; anything else is `404`, as for non-members.
- Reports the delegation (acting service, reference) in the principal, so downstream audit events show who
  acted for whom.

Resuming or retrying an execution requests a fresh delegation with the same scopes from the person doing it,
who must be the original requester.

## Alternatives

- **Service token with an "on behalf of" header:** the downstream services would have to trust the agent
  engine with every user's authority. A compromised agent engine could act as anyone.
- **Storing the user's refresh token:** grants far more than the agent needs, for far longer, and couples
  agents to browser sessions.
- **OAuth 2.0 Token Exchange (RFC 8693) through a full authorization server:** the same idea with more moving
  parts. The control plane already issues and validates RS256 tokens, so the delegation endpoint is the
  minimal equivalent and can be replaced by token exchange when an external IdP is introduced.
- **Agent definitions in the control plane:** a cross-service read and distributed consistency on every
  execution, for no isolation benefit.

## Consequences

- Downstream services keep a single authorization path: they call `/internal/v1/authorize` with whatever
  bearer credential they received. Budgets, data classification, and model permissions apply to agents
  exactly as to people.
- An agent can never do more than its requester can do now, and only in one workspace.
- Every authorized call costs a control plane round trip. Worker authorizers cache decisions for at most 10
  seconds.

## Trade-offs

- A delegation lives as long as the execution's deadline. Revocation is still immediate because it is
  checked on every use.
- Delegations are not individually revocable yet (only through the underlying session or API key). Explicit
  revocation by `jti` can be added with the approval center in Phase 5.

## Current implementation status

Implemented in Phase 4:

- Control plane: `nexus_control/accounts/delegation.py` and `internal/views.py` (`DelegationView`, delegation
  handling in `AuthorizeView`).
- Agent engine: `nexus_agents/executions.py` and `secrets_box.py`.

Tests cover scope narrowing, the workspace binding, refused re-delegation, unauthorized services, expiry,
session revocation, and permission changes after issuance.
