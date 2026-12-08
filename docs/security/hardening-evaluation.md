# Security hardening evaluation (Phase 11)

## PostgreSQL row-level security

**Evaluated, not adopted.** Tenant isolation is enforced in every query by organization and workspace filters, which
are covered by cross-tenant tests for every tenant-scoped endpoint (ADR-0008). Each service also has its own database
and login role.

Adding RLS would need two changes:

- a per-request `SET app.organization_id` on every connection, including pooled async connections and Celery
  workers;
- policies on about 60 tables.

RLS is worth adding as defense in depth for the most sensitive tables (audit events, approvals, memory) once a
connection-level tenant context exists. It is recorded as a follow-up, not implemented.

## OIDC single sign-on (IAM-005, MAY)

**Not implemented.** The control plane's sessions, refresh tokens, and API keys are independent of the identity
source. An OIDC login would add one more way to create a session: authorization code with PKCE, plus
issuer/audience/nonce validation and organization mapping. It is listed as a follow-up.

## Hardening in place (verified in earlier phases)

- **Credentials:** Argon2id passwords; RS256 tokens bound to sessions; rotating refresh tokens with reuse detection;
  keyed-hash API keys; AES-GCM at rest for provider and integration credentials.
- **Audit and policy:** append-only audit trail with integrity hashes; separation of duties on approvals; SSRF
  checks for provider URLs, MCP servers, Git, and HTTP Request nodes; feature flags for risky capabilities.
- **Runtime isolation:** hardened containers (non-root, read-only filesystem, no capabilities); sandboxes started
  through a restricted Docker proxy.
- **Telemetry:** redaction of secrets and prompts before export (Phase 9).
- **Scanning in CI:** Trivy, Bandit, and dependency review.

## Known accepted findings

- `spring-webmvc` 6.2.19 in the workflow bridge has two critical CVEs; the fix exists only in Spring 7, and Flowable
  7.2 requires Spring Boot 3. The user accepted the risk on 2026-12-07: the bridge is reachable only on the internal
  network behind a service token.
- The `Security / Dependency review` job fails with HTTP 403: dependency review is unavailable on this private
  repository's plan.
