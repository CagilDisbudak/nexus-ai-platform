# ADR-0009: Authentication tokens, sessions, and revocation

- Status: Accepted
- Date: 2026-12-05

## Context

The brief requires email/password authentication, JWT access and refresh tokens, rotation, revocation, and
API keys. Other services (FastAPI, later AgentCore Identity) must validate user identity without sharing a
secret. Browser storage of tokens must resist XSS exfiltration and CSRF.

## Decision

- **Passwords:** Argon2id (OWASP parameters: 19 MiB memory, 2 iterations, parallelism 1), Django password
  validators (minimum length 12, common-password and similarity checks).
- **Signing:** RS256 with a `kid` derived from the RFC 7638 JWK thumbprint. The control plane publishes
  `/.well-known/jwks.json` (current and previous public keys for rotation). Verification uses an algorithm
  allowlist and checks `iss`, `aud`, `exp`, `nbf`, `iat`, and a `typ` claim.
- **Sessions:** each login creates an `AuthSession` with an absolute lifetime (default 30 days). Access
  tokens (default 10 minutes) carry `sid`; authentication loads the session and user in one query and rejects
  revoked sessions immediately.
- **Refresh tokens:** JWTs (`typ=refresh`, default 7 days, never beyond the session lifetime) whose `jti`
  is stored in `RefreshToken`. Every refresh locks the row, marks it used, and issues a child token.
  Presenting an already-used token within a 10-second leeway (concurrent tabs) issues a new child without
  revocation; outside the leeway it is treated as theft and revokes the entire session.
- **Browser transport:** access token in memory only; refresh token in an `HttpOnly`, `SameSite=Strict`
  cookie scoped to `/api/v1/auth` (`Secure` in production). Cookie-authenticated endpoints accept only JSON
  and validate the `Origin` header. Programmatic clients may opt into body transport explicitly.
- **Revocation:** logout revokes the session; users can revoke individual sessions; changing the password
  revokes all other sessions.
- **API keys:** `nxs_<prefix>_<secret>` with a 160-bit+ random secret; stored as HMAC-SHA-256 with a server
  key; looked up by prefix; constant-time comparison; bound to organization (optional workspace), owner, and
  scopes. Effective permissions are the intersection of key scopes and the owner's current permissions.

## Alternatives

- **djangorestframework-simplejwt:** solid, but HS256 by default, no session binding or reuse-detection
  leeway, and refresh-family revocation would need custom code anyway.
- **Opaque tokens with introspection only:** simple revocation, but every service would need an
  introspection call per request.
- **Server-side sessions with cookies only:** good for the dashboard, weaker for SDKs and other services.

## Consequences

- Immediate revocation in the control plane at the cost of one indexed query per request (which also loads
  the user, so no extra round trip compared to standard Django authentication).
- Other services validate signatures locally; session revocation reaches them within the access-token
  lifetime (≤ 10 minutes) unless they consult the internal session-status API for sensitive operations.

## Trade-offs

- Key management: development auto-generates a key pair into a Docker volume; production must provide keys
  from a secret store (enforced at startup).
- Strict rotation can log users out on true concurrent reuse beyond the leeway; considered acceptable.

## Current implementation status

Implemented in Phase 1 (`nexus_control.accounts`, `nexus_control.iam`).
