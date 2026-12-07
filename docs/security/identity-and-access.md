# Identity and Access

This document describes how NexusAI authenticates principals, authorizes actions, isolates tenants, and
records audit events. Decisions: [ADR-0008](../adr/0008-tenant-isolation.md),
[ADR-0009](../adr/0009-authentication-tokens-and-sessions.md), [ADR-0010](../adr/0010-scoped-rbac-model.md).

**Implementation status:** Phase 1 (control plane). Items marked *(planned)* are not implemented yet.

## 1. Principals

| Principal | Authenticates with | Notes |
|---|---|---|
| User | Email + password → access/refresh tokens | Interactive use (dashboard) |
| API key | `nxs_…` secret | Acts for its owner, limited to its scopes, organization, and optional workspace |
| Service account (P5) | Its own `nxs_…` API keys | Non-human automation with its own role assignments; never a member, cannot decide approvals ([ADR-0029](../adr/0029-service-accounts-and-invitations.md)) |
| System | Internal | Background processes; recorded as `actor_type=system` in audit events |

## 2. Authentication

### 2.1 Passwords

- Argon2id with OWASP-recommended parameters (memory 19 MiB, 2 iterations, parallelism 1).
- Validation: minimum 12 characters, maximum 256, not entirely numeric, not a common password, not too
  similar to the email or display name.
- Login failures return a generic `authentication_failed` error; a dummy hash is computed for unknown emails
  so response timing does not reveal account existence.
- Registration mode (`NEXUS_REGISTRATION_MODE`): `open` (default for local development), `invite_only`
  (registration requires a valid `invitation_token` for the same email), `disabled` (nobody can register).
- Invitation links (P5): administrators with `member:manage` create an invitation for an email and roles; the
  response is identical whether or not the email is registered, and the link is shown once. The public preview
  shows only the organization name, a masked email, the expiry, and the status; accepting requires a signed-in
  person with the same email and is single-use (expiry 7 days).

### 2.2 Tokens and sessions

| Token | Format | Lifetime (default) | Storage (browser) |
|---|---|---|---|
| Access token | JWT RS256, claims `iss`, `aud`, `sub`, `sid`, `jti`, `iat`, `nbf`, `exp`, `typ=access` | 10 minutes | Memory only |
| Refresh token | JWT RS256, claims `iss`, `aud` (`<issuer>:refresh`, never accepted as an access token), `sub`, `sid`, `jti`, `iat`, `nbf`, `exp`, `typ=refresh` | 7 days, capped by the session's absolute lifetime (30 days) | `HttpOnly`, `SameSite=Strict`, `Path=/api/v1/auth` cookie (`Secure` outside development) |

- Every login creates an `AuthSession`. Access tokens are bound to it through `sid`; the control plane
  rejects tokens of revoked or expired sessions on every request.
- **Rotation:** `POST /api/v1/auth/refresh` locks the presented token's row, marks it used, and issues a
  new token in the same session. A token that was already used is accepted within a 10-second leeway (for
  concurrent tabs); outside the leeway the session is revoked (`refresh_token_reuse`) and an audit event is
  recorded.
- **Revocation:** logout (`POST /api/v1/auth/logout`), session revocation
  (`DELETE /api/v1/users/me/sessions/{id}`), and password change (revokes all other sessions).
- **Signing keys:** `kid` is the RFC 7638 thumbprint. `GET /.well-known/jwks.json` publishes the current key
  and any configured previous public keys so other services can validate tokens during rotation. In
  `development`, a key pair is generated automatically into a persistent volume; in `production`, a key file
  must be provided (startup fails otherwise).

### 2.3 CSRF and CORS

- Only `application/json` request bodies are accepted (form submissions are rejected with `415`).
- Cookie-authenticated endpoints (`refresh`, `logout`) additionally require the `Origin` header, when
  present, to match `NEXUS_ALLOWED_ORIGINS` or the request host.
- CORS is disabled unless `NEXUS_CORS_ALLOWED_ORIGINS` lists explicit origins; the dashboard is served
  same-origin through the edge and needs no CORS.

### 2.4 API keys

- Format `nxs_<12-character prefix>_<43-character secret>` (256-bit secret, base64url).
- Stored as `HMAC-SHA-256(server key, secret)`; the full key is returned exactly once at creation.
- Bound to one organization, an owner, an explicit list of scopes, an optional workspace, and an optional
  expiry (maximum 365 days, default 90).
- Effective permissions = key scopes ∩ owner's current effective permissions. Removing the owner from the
  organization or revoking their roles immediately restricts the key.
- API keys cannot manage API keys, change memberships, or change role assignments (these scopes are not
  grantable to keys), which prevents a leaked key from escalating or persisting access.
- Account and lifecycle operations require an interactive session and reject API keys: creating
  organizations, changing the password or profile, and listing or revoking sessions. `GET /api/v1/users/me`
  remains available to keys as a "who am I" check.
- `last_used_at` is updated at most once per minute per key to avoid write amplification.
- Successful refresh-token rotations are not audited individually (they occur every few minutes per active
  user); logins, logouts, failed logins, refresh-token reuse, session revocations, and password changes are.

## 3. Authorization

### 3.1 Model

- **Permissions** are `resource:action` codes with a scope level (platform, organization, workspace).
- **Roles** are permission sets. System roles are defined in code and synchronized after migrations.
- **Role assignments** bind a user to a role at the platform, one organization, or one workspace.
- **Baseline:** every active organization member can read the organization profile and the role catalog
  (`organization:read`, `role:read`), even with only workspace-scoped roles.
- **Evaluation:** organization-level actions consider organization-scoped assignments; workspace-level
  actions consider organization-scoped assignments plus assignments on that workspace.
- **Workspace access:** a principal can address a workspace if it holds at least one workspace-level
  permission in it (for example an API key bound to the workspace with only `model:invoke`); otherwise the
  workspace is reported as not found. Listing workspaces requires `workspace:read`.

### 3.2 Permission catalog and system roles (Phases 1–6)

| Permission | Scope | Platform Admin | Org Admin | Developer | AI Engineer | Operator | Security Reviewer | Auditor | Viewer |
|---|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `platform:read` | platform | ✓ | | | | | | | |
| `platform:manage` | platform | ✓ | | | | | | | |
| `organization:read` | organization | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `organization:update` | organization | | ✓ | | | | | | |
| `member:read` | organization | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `member:manage` | organization | | ✓ | | | | | | |
| `role:read` | organization | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `workspace:create` | organization | | ✓ | | | | | | |
| `workspace:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `workspace:update` | workspace | | ✓ | | | | | | |
| `api_key:read` | organization | | ✓ | | | | ✓ | ✓ | |
| `api_key:create` | organization | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `api_key:manage` | organization | | ✓ | | | | | | |
| `audit:read` | organization | | ✓ | | | | ✓ | ✓ | |
| `model:read` | organization | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `model:configure` | organization | | ✓ | | ✓ | | | | |
| `model:invoke` | workspace | | ✓ | ✓ | ✓ | | | | |
| `usage:read` | organization | | ✓ | | ✓ | ✓ | ✓ | ✓ | |
| `knowledge:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `knowledge:manage` | workspace | | ✓ | | ✓ | | | | |
| `knowledge:query` | workspace | | ✓ | ✓ | ✓ | | | | ✓ |
| `agent:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `agent:configure` | workspace | | ✓ | | ✓ | | | | |
| `agent:execute` | workspace | | ✓ | ✓ | ✓ | ✓ | | | |
| `memory:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `memory:manage` | workspace | | ✓ | | ✓ | | | | |
| `integration:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `integration:manage` | workspace | | ✓ | | ✓ | | | | |
| `tool:execute_read` | workspace | | ✓ | ✓ | ✓ | ✓ | | | |
| `tool:execute_write` | workspace | | ✓ | ✓ | ✓ | ✓ | | | |
| `approval:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `approval:approve` | workspace | | ✓ | | | | ✓ | | |
| `service_account:read` | organization | | ✓ | | | | ✓ | ✓ | |
| `service_account:manage` | organization | | ✓ | | | | | | |
| `repository:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `repository:manage` | workspace | | ✓ | ✓ | ✓ | | | | |
| `sandbox:execute` | workspace | | ✓ | ✓ | ✓ | | | | |
| `evaluation:read` | workspace | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `evaluation:manage` | workspace | | ✓ | | ✓ | | | | |

Later phases extend the catalog and update this table. `approval:approve` and `service_account:manage` are not
grantable to API keys; approval decisions additionally require a signed-in person. Running an agent needs `agent:execute` and `model:invoke`; each tool additionally needs its own
permission (`knowledge:query`, `memory:read`, or `agent:execute`), checked on every call. `model:configure` is never grantable to API keys.

### 3.3 Rules

- Non-members of the owning organization receive `404` for its resources; members without permission
  receive `403`.
- **No escalation:** granting a role requires holding all of its permissions at the target scope; API key
  scopes must be a subset of the creator's permissions.
- **Last administrator:** the final organization-scoped Organization Administrator cannot be removed or
  demoted; concurrent changes serialize on the organization row.
- **Platform administrators** receive no implicit tenant permissions.
- Members may leave an organization themselves unless they are its last administrator.

## 3a. Services other than the control plane (Phase 2+)

- Services forward the caller's credential to `POST /internal/v1/authorize` and enforce the returned
  permissions; revocations reach them within the decision cache TTL (default 30 seconds, configurable,
  `0` disables caching). See [ADR-0014](../adr/0014-service-to-service-authorization-and-audit.md).
- Internal endpoints require a per-service token (`NEXUS_INTERNAL_SERVICE_TOKENS`), are absent from the public
  OpenAPI documents, and are not routed by the edge.
- Model provider credentials are encrypted with AES-256-GCM bound to organization and provider
  ([ADR-0016](../adr/0016-provider-credential-encryption.md)) and are never returned.
- Provider URLs are checked against SSRF rules: link-local, metadata, unspecified, multicast, and reserved
  addresses are always blocked; loopback is blocked unless explicitly enabled; private networks are allowed by
  default for self-hosted models (operators can disable them). DNS rebinding between the check and the
  provider call is a documented limitation.
- Data-classification enforcement: a workspace's data only reaches providers whose
  `max_data_classification` is at least the workspace's classification, including on retries and fallback.
- **Delegation tokens (Phase 4, [ADR-0022](../adr/0022-agent-engine-ownership-and-delegated-authorization.md)):**
  background agent executions act for their requester with a delegation token issued by
  `POST /internal/v1/delegations`. Only services in `NEXUS_DELEGATION_SERVICES` may request one; the token
  is an RS256 JWT (`typ=delegation`, audience `<issuer>:delegation`) bound to one organization and workspace,
  limited to scopes the requester holds, valid for the execution's timeout plus 5 minutes (at most
  `NEXUS_DELEGATION_MAX_TTL_SECONDS`), and never usable to obtain another delegation. On every use the
  control plane re-validates the underlying session or API key and grants `scopes ∩ current permissions`, so
  logouts, revoked keys, and removed roles stop running agents. The agent engine stores the token encrypted
  (AES-256-GCM bound to the execution, `NEXUS_AGENTS_ENCRYPTION_KEY`). Issuance is audited as
  `delegation.issued`, and downstream audit events record the acting service and execution.
- **Agent tools:** the model is offered only the agent's configured tools; skills cannot add tools
  ([ADR-0024](../adr/0024-skills-framework.md)). Every call is re-authorized with the delegation token,
  denials are recorded and audited, and side-effecting calls are audited as `agent.tool_invoked`.
- **MCP tools (P5, [ADR-0026](../adr/0026-mcp-integration-hub.md), [ADR-0027](../adr/0027-tool-risk-categories-and-policy.md)):**
  the hub is the only component that talks to MCP servers. stdio commands come only from the operator allowlist;
  HTTP server URLs pass the SSRF rules before every connection; credentials are AES-256-GCM encrypted and
  write-only. Discovered tools stay disabled until an administrator confirms their risk category; a changed tool
  is disabled again. Read-only tools need `tool:execute_read`, all others `tool:execute_write`; arguments are
  validated, outputs size-limited, calls time-limited, and descriptions and outputs are treated as untrusted data.
- **Approvals (P5, [ADR-0028](../adr/0028-approval-center.md)):** external writes, privileged, and destructive tools
  (and internal writes when configured) need an approval bound to the SHA-256 hash of the exact action; approvals
  are single-use, bound to the requester, decided only by signed-in people with `approval:approve`, with separation
  of duties by default; the decision history is append-only (PostgreSQL triggers).
- **Sandboxes (P6, [ADR-0030](../adr/0030-sandbox-runner-and-isolation-boundary.md)):** agent code runs only in
  sandbox containers with uid 10001, a read-only root, tmpfs workspaces, no network, no capabilities,
  no-new-privileges, PID/memory/CPU limits, no host mounts, and a minimal environment. Only the sandbox runner reaches
  the Docker API, through a proxy limited to containers and exec. This is a single-tenant boundary; public
  multi-tenant use requires gVisor, Kata, Firecracker, or a dedicated sandbox host.
- **Repositories (P6, [ADR-0031](../adr/0031-code-intelligence.md)):** Git sources are https only and SSRF-checked
  (private networks refused by default), cloned without hooks, credentials, LFS, or submodules; archives are
  extracted safely; likely secret files are excluded from snapshots.
- **Agent memory:** agents can only propose long-term memory; nothing is used until a person with
  `memory:manage` approves it, and proposals containing personal data are refused
  ([ADR-0025](../adr/0025-agent-memory.md)).

## 4. Tenant isolation

See [ADR-0008](../adr/0008-tenant-isolation.md). In Phase 1 every query on tenant data is filtered by the
organization resolved from the URL or the resource, and cross-tenant API tests cover organizations,
workspaces, members, role assignments, API keys, and audit events.

## 5. Audit trail

| Field | Description |
|---|---|
| `occurred_at`, `id` | UTC time and UUIDv7 |
| `organization_id`, `workspace_id` | Tenant context (null for platform-level events such as failed logins for unknown emails) |
| `actor_type`, `actor_id`, `actor_label` | `user`, `api_key`, `system`, or `anonymous`; label is the email snapshot or key prefix |
| `action` | Dotted verb, for example `auth.login.succeeded`, `organization.created`, `role_assignment.created`, `api_key.revoked` |
| `resource_type`, `resource_id` | Target of the action |
| `outcome` | `success`, `failure`, or `denied` |
| `correlation_id`, `execution_id`, `approval_id` | Correlation (execution and approval references from P4/P5) |
| `ip_address`, `user_agent` | Client metadata (client IP derived through trusted proxies only) |
| `metadata` | Sanitized JSON: keys such as `password`, `token`, `secret`, `authorization`, `api_key`, `cookie` are redacted recursively |
| `integrity_hash` | HMAC-SHA-256 over the canonical event content with a key derived from the server secret |

**Immutability:** there are no update or delete endpoints; the model and queryset refuse updates and
deletes; a PostgreSQL trigger rejects `UPDATE` and `DELETE` unless the transaction sets
`nexus.audit_purge = 'on'`, which only the retention purge command does.
`python manage.py verify_audit_integrity` recomputes hashes to detect modified rows.

**Limitations (documented honestly):**

- A database superuser can bypass the trigger and, with access to the server secret, recompute hashes.
  Tamper-evidence against privileged insiders requires exporting events to write-once storage (for example
  S3 Object Lock) — planned for P11.
- Per-row hashes detect modification, not deletion of entire rows by a superuser; hash chaining or external
  anchoring is planned for P11.
- Failed logins for unknown emails are recorded without an organization.
- User deletion workflows that reconcile personal data in audit events with retention obligations are
  planned (P11). NexusAI makes no regulatory compliance claims.

## RAG evaluations and derived indexes (Phase 7)

- `evaluation:read` and `evaluation:manage` follow `knowledge:read` and `knowledge:manage` in every system role.
  Starting, cancelling, resuming, or deleting a run needs `evaluation:manage`; runs also need `knowledge:query`, and
  `model:invoke` when the answer mode, a strategy, or the judge calls a model.
- A run executes in the knowledge worker with a delegation token (ADR-0022): the control plane's default
  `NEXUS_DELEGATION_SERVICES` includes `knowledge-engine`. The token holds only the scopes the run needs, is stored
  with AES-256-GCM bound to the run ID (`NEXUS_KNOWLEDGE_ENCRYPTION_KEY`), is re-validated by the control plane on
  every use, and is deleted when the run ends. Only the requester can resume a run, with a fresh delegation.
- Elasticsearch and Neo4j (enterprise profile) hold derived copies of chunk text, entity names, and code structure.
  Every query filters organization and workspace server-side, and every hit is re-checked in PostgreSQL before it
  is returned. Elasticsearch has basic authentication and no published port; Neo4j Browser listens on `127.0.0.1`
  only and is an operator tool (Neo4j Community has a single user), not a tenant-facing interface.
- Prompts of model-based strategies and of the judge mark retrieved passages as untrusted data; model replies are
  parsed as data and never executed.
