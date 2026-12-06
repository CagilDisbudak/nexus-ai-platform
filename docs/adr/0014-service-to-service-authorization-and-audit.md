# ADR-0014: Service-to-service authorization and audit delivery

- Status: Accepted
- Date: 2026-12-05

## Context

From Phase 2 on, services other than the control plane (starting with the LLM gateway) serve end users
directly. They must enforce the same sessions, API key rules, scoped roles, and tenant isolation as the control
plane, and their security-relevant actions must land in the single, append-only audit log the control plane
owns (ADR-0007, ADR-0008). ADR-0009 anticipated local JWT validation through JWKS, but API keys cannot be
validated without the control plane's database, and duplicating permission logic in every service would let
the rules drift.

## Decision

1. **Credential forwarding.** A service never interprets the caller's credential itself. It forwards the
   bearer token or API key, plus the target organization and/or workspace, to the control plane's
   `POST /internal/v1/authorize`. The response contains the principal, the effective permissions at that
   scope, and the workspace's data classification. Non-members receive `404`, invalid credentials `401` with
   the subject's error code (`token_expired`, `session_revoked`, …), which the service relays unchanged.
2. **Service authentication.** Each service has its own high-entropy token
   (`NEXUS_INTERNAL_SERVICE_TOKENS="llm-gateway:<token>,…"`), compared in constant time. Internal routes live
   under `/internal/v1`, are excluded from the public OpenAPI document, and are never routed by the edge.
   Service-token failures return `403`, so they cannot be confused with subject failures.
3. **Decision cache.** Positive decisions are cached in the calling service for at most
   `NEXUS_GATEWAY_AUTHZ_CACHE_TTL_SECONDS` (default 30 s), keyed by a SHA-256 of the credential and the scope.
   Revoking a session, key, or role therefore takes effect in other services within that TTL; the control
   plane itself enforces revocation immediately. If the control plane is unreachable, services fail closed
   (`503`).
4. **Audit delivery through a transactional outbox.** Services write audit events into an outbox table in
   their own database, in the same transaction as the state change. A relay delivers batches to the control
   plane's `POST /internal/v1/audit-events`, retrying with exponential backoff; the control plane
   deduplicates by event ID (the outbox row's UUIDv7), so redelivery is harmless. The control plane computes
   the integrity hash at ingestion and adds `metadata.source = <service>`.

## Alternatives

- **Local JWT validation with JWKS only:** no network hop, but no API key support, no immediate session
  revocation, and permission evaluation duplicated per service. JWKS remains published for future
  resource servers (for example AgentCore Identity) and as a possible pre-check.
- **Permissions embedded in tokens:** fast, but large tokens, stale permissions until expiry, and no
  per-workspace context.
- **Synchronous audit HTTP calls:** simpler, but a control-plane outage would either block writes or lose
  audit events.
- **Policy engine (OPA/Cedar) shared by services:** a valid evolution once relationship rules grow; today the
  control plane's RBAC is the single source of truth.

## Consequences

- One implementation of authentication and authorization; services stay thin.
- An extra request per uncached decision (sub-millisecond locally; bounded by the cache in steady state).
- Audit events from services appear in the organization audit log with their source service, verified by an
  end-to-end check through the Compose edge (Phase 2).

## Trade-offs

- A bounded revocation delay (≤ TTL) in non-control-plane services, documented in
  [identity-and-access.md](../security/identity-and-access.md).
- Audit events from services become visible after relay latency (seconds), not instantly.
- Static shared service tokens are simpler than mTLS or workload identity; rotation requires a coordinated
  restart (planned improvement in Phase 11).

## Current implementation status

Implemented in Phase 2: control plane `nexus_control.internal`, gateway `security/authz.py` and `audit.py`.
