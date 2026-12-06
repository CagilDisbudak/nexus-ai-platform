# API Conventions

These conventions apply to every NexusAI HTTP API. Each service publishes an OpenAPI document generated from
code and checked for drift in CI: [`openapi/control-plane.yaml`](openapi/control-plane.yaml) and
[`openapi/llm-gateway.json`](openapi/llm-gateway.json) (interactive gateway docs: `/api/v1/llm/docs`).

## Base paths and versioning

- All public endpoints live under `/api/v1`. Breaking changes require a new major path (`/api/v2`).
  Additive changes (new fields, new endpoints) are allowed within a version.
- Internal service-to-service endpoints live under `/internal/v1` and are never routed by the edge.
- Health endpoints: `GET /health/live` (process is up) and `GET /health/ready` (dependencies reachable).
- Interactive documentation for the control plane: `/api/v1/docs` (Swagger UI) and the raw schema at
  `/api/v1/schema`.

## Resource paths

- Organization administration resources are nested under the organization:
  `/api/v1/organizations/{organization_id}/members`, `/workspaces`, `/role-assignments`, `/api-keys`,
  `/audit-events`.
- Individually addressed resources with globally unique IDs use flat paths (`/api/v1/workspaces/{id}`); the
  owning tenant is derived from the resource itself.
- Workspace resources introduced in later phases use flat collection paths with a required `workspace_id`
  filter or body field (for example `GET /api/v1/agents?workspace_id=…`), matching the brief's endpoint
  catalog while keeping tenant context explicit and visible in logs.

## Authentication

| Method | Header | Use |
|---|---|---|
| Access token (JWT, RS256) | `Authorization: Bearer <token>` | Dashboard and interactive clients |
| API key | `Authorization: Bearer nxs_…` or `X-API-Key: nxs_…` | Automation, SDKs |
| Refresh token | `nexus_refresh` cookie (browser) or JSON body field (opt-in) | Only `POST /api/v1/auth/refresh` and `/logout` |

Details: [identity-and-access.md](../security/identity-and-access.md).

## Errors (RFC 9457 problem details)

Errors use `Content-Type: application/problem+json`:

```json
{
  "type": "urn:nexus:problem:validation_error",
  "title": "Validation failed",
  "status": 400,
  "detail": "One or more fields are invalid.",
  "code": "validation_error",
  "instance": "/api/v1/organizations",
  "correlation_id": "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
  "errors": [{ "field": "slug", "code": "invalid", "message": "Use lowercase letters, numbers, and hyphens." }]
}
```

| Status | `code` examples | Meaning |
|---|---|---|
| 400 | `validation_error`, `parse_error` | Invalid input |
| 401 | `not_authenticated`, `authentication_failed`, `token_expired`, `session_revoked` | Missing or invalid credentials |
| 403 | `permission_denied`, `registration_disabled`, `origin_not_allowed` | Authenticated but not allowed |
| 404 | `not_found` | Does not exist **or** belongs to another organization |
| 405 / 406 / 415 | `method_not_allowed`, `not_acceptable`, `unsupported_media_type` | Protocol errors (only JSON bodies are accepted) |
| 409 | `conflict`, `last_admin`, `idempotency_conflict` | State conflict |
| 413 | `payload_too_large` | Request body above the configured limit |
| 429 | `throttled` | Rate limit exceeded (`Retry-After` header) |
| 500 | `internal_error` | Unexpected error; details only in server logs |

## Correlation IDs

- Clients may send `X-Request-ID` (1–128 characters of `[A-Za-z0-9._:-]`); otherwise the server generates a
  UUIDv7. The value is returned in the `X-Request-ID` response header, included in every log line and audit
  event, returned in problem details, and propagated to downstream services.

## Pagination, filtering, sorting

- **Limit/offset** for bounded collections: `?limit=` (default 50, maximum 200) and `?offset=`. Responses:
  `{"count": 120, "next": "…", "previous": null, "results": [...]}`.
- **Cursor** for append-only, time-ordered collections (audit events): `?cursor=` and `?limit=`. Responses:
  `{"next": "…", "previous": "…", "results": [...]}`.
- Small, bounded collections are returned as plain JSON arrays without pagination: the caller's
  organizations, an organization's workspaces, roles, and permissions.
- Filters are explicit query parameters documented per endpoint (for example `?action=`, `?outcome=`,
  `?occurred_after=`). Sorting uses `?ordering=field` or `?ordering=-field` with a documented allowlist.

## Partial updates (PATCH)

- A `PATCH` body contains only the fields to change; omitted fields keep their value.
- `null` clears a field where the resource allows an empty value. Examples: a model's `rpm_limit` and
  `default_reasoning_effort`, or a provider's `base_url`, which then falls back to the provider kind's
  default endpoint.
- For any other field, `null` is rejected with `400 validation_error` naming the field; it is never silently
  ignored.
- Secrets are not cleared with `null`: provider API keys are removed with `clear_api_key: true`.

## Idempotency (Phase 4+)

Side-effecting commands listed in DIST-001 accept `Idempotency-Key` (1–255 characters). The server stores
the key with a fingerprint of the method, path, principal, and canonical body:
same key and fingerprint → the original response is replayed; same key with a different fingerprint →
`409 idempotency_conflict`; concurrent duplicates wait for or observe the first request's result. Records
are enforced by database unique constraints and expire after a documented retention period.

## Request limits and rate limits

- Request bodies above `NEXUS_MAX_REQUEST_BYTES` (default 1 MiB for JSON APIs) are rejected with `413`.
- Rate limits (Redis-backed counters): login 10/min per IP and 5/min per email, registration 5/hour per IP,
  refresh 30/min per IP, authenticated API traffic 600/min per principal. Exceeding a limit returns `429` with
  `Retry-After`.

## Streaming (Phase 3+)

- Server-to-client streams use SSE (`text/event-stream`) with `id:` fields from persisted events so clients
  resume with `Last-Event-ID`. Because `EventSource` cannot send headers, streams authenticate with a
  short-lived, single-purpose stream token obtained from an authenticated endpoint.
- WebSocket is used only where bidirectional communication is required.

## Phase 1 endpoint catalog (control plane)

| Method | Path | Permission |
|---|---|---|
| POST | `/api/v1/auth/register` | public (registration mode) |
| POST | `/api/v1/auth/login` | public |
| POST | `/api/v1/auth/refresh` | refresh token |
| POST | `/api/v1/auth/logout` | refresh token or access token |
| GET, PATCH | `/api/v1/users/me` | authenticated |
| POST | `/api/v1/users/me/password` | authenticated |
| GET | `/api/v1/users/me/sessions` | authenticated |
| DELETE | `/api/v1/users/me/sessions/{session_id}` | authenticated (own sessions) |
| GET | `/.well-known/jwks.json` | public |
| GET, POST | `/api/v1/organizations` | authenticated (lists own organizations) |
| GET, PATCH | `/api/v1/organizations/{id}` | `organization:read`, `organization:update` |
| GET, POST | `/api/v1/organizations/{id}/members` | `member:read`, `member:manage` |
| GET, DELETE | `/api/v1/organizations/{id}/members/{membership_id}` | `member:read`, `member:manage` |
| GET, POST | `/api/v1/organizations/{id}/role-assignments` | `member:read`, `member:manage` |
| DELETE | `/api/v1/organizations/{id}/role-assignments/{assignment_id}` | `member:manage` |
| GET, POST | `/api/v1/organizations/{id}/workspaces` | `workspace:read` (filtered), `workspace:create` |
| GET, PATCH | `/api/v1/workspaces/{id}` | `workspace:read`, `workspace:update` |
| GET, POST | `/api/v1/organizations/{id}/api-keys` | own keys or `api_key:read`; `api_key:create` |
| DELETE | `/api/v1/organizations/{id}/api-keys/{key_id}` | owner or `api_key:manage` |
| GET | `/api/v1/organizations/{id}/audit-events` | `audit:read` |
| GET | `/api/v1/roles`, `/api/v1/permissions` | authenticated |
| GET | `/api/v1/system/health` | authenticated |
| GET | `/health/live`, `/health/ready` | public (not routed by the edge except through `/api/v1/system/health`) |

## Phase 2 endpoint catalog (LLM gateway)

The edge routes these paths to the gateway; everything else under `/api/` goes to the control plane.

| Method | Path | Permission |
|---|---|---|
| GET, POST | `/api/v1/organizations/{id}/model-providers` | `model:read`, `model:configure` |
| GET, PATCH, DELETE | `/api/v1/organizations/{id}/model-providers/{provider_id}` | `model:read`, `model:configure` |
| POST | `/api/v1/organizations/{id}/model-providers/{provider_id}/test` | `model:configure` |
| GET | `/api/v1/organizations/{id}/model-providers/{provider_id}/discover` | `model:configure` |
| GET, POST | `/api/v1/organizations/{id}/models` | `model:read`, `model:configure` |
| PATCH, DELETE | `/api/v1/organizations/{id}/models/{model_id}` | `model:configure` |
| GET, POST | `/api/v1/organizations/{id}/budgets` | `model:read`, `model:configure` |
| PATCH, DELETE | `/api/v1/organizations/{id}/budgets/{budget_id}` | `model:configure` |
| GET | `/api/v1/organizations/{id}/llm-usage`, `/llm-usage/summary` | `usage:read` |
| GET | `/api/v1/organizations/{id}/model-health` | `model:read` |
| GET | `/api/v1/llm/models?workspace_id=…` | `model:invoke` in the workspace |
| POST | `/api/v1/llm/chat/completions` | `model:invoke` in the workspace (`workspace_id` in the body or `X-Nexus-Workspace`) |

- **Usage filters:** `?workspace_id=`, `?user_id=`, `?model_alias=`, `?status=success|error`, and `?days=`
  (1–365, the same window as the summary's `?days=`). Summary day buckets are UTC calendar days.
- **Model catalog:** `GET /api/v1/llm/models` lists the models the caller may use in the workspace: enabled,
  with an enabled provider permitted for the workspace's data classification. Each entry has the alias,
  provider, `simulated`, capabilities, context window, prices and cost basis, `default_reasoning_effort`,
  and `approved` (models that `routing.approved_only` keeps).

### Chat completions

Requests and responses follow the OpenAI chat-completions shape, extended with:

- request fields `workspace_id`, `model` (alias) **or** `routing` (`strategy`, `local_only`, `approved_only`),
  `fallbacks` (aliases), `reasoning_effort` (`none|low|medium|high`);
- a `nexus` object in responses: `request_id`, `model_alias`, `provider_kind`, `simulated`, `usage_estimated`,
  `reasoning_tokens`, `cost` (`amount_usd`, `basis`: `provider_price | operational_estimate | none`),
  `latency_ms`, `fallback_from`, `route` (one entry per attempted model with outcome and tries), `warnings`.

Gateway-specific problem codes: `402 budget_exceeded`, `403 data_classification_violation`,
`404 model_not_found`, `422 model_not_eligible | no_eligible_model`, `400 context_window_exceeded`,
`502 provider_<kind>` (with `route`), `503 providers_unavailable` (all circuits open; `Retry-After`).

### Streaming (`"stream": true`)

`text/event-stream` over POST, in this order:

1. `event: nexus.route` — selected model, provider kind, `simulated`, `fallback_from`, attempts.
2. Optional `event: nexus.reasoning` — `{"status": "reasoning"}` once, when a model starts hidden reasoning
   (reasoning text is never sent).
3. Unnamed events with OpenAI `chat.completion.chunk` payloads; the last one carries `finish_reason` (and
   `tool_calls` when present).
4. `event: nexus.usage` — tokens (including `reasoning_tokens`, `estimated`), cost and basis, `latency_ms`,
   `time_to_first_token_ms`, `status`, `warnings`.
5. `data: [DONE]`.

If the provider fails after the first event, an `event: error` with a problem `code` precedes
`nexus.usage`; fallback is only possible before the first event.

## Phase 3 endpoint catalog (knowledge engine)

The edge routes `/api/v1/knowledge/` to the knowledge engine. Every resource belongs to one workspace; a caller
outside it receives `404`, a member without the permission `403`.

| Method | Path | Permission |
|---|---|---|
| GET, POST | `/api/v1/knowledge/bases?workspace_id=…` | `knowledge:read`, `knowledge:manage` |
| GET, PATCH, DELETE | `/api/v1/knowledge/bases/{kb_id}` | `knowledge:read`, `knowledge:manage` |
| GET | `/api/v1/knowledge/bases/{kb_id}/documents` (`?status=`, `?search=`, `limit`/`offset`) | `knowledge:read` |
| POST | `/api/v1/knowledge/bases/{kb_id}/documents` (multipart: `file`, optional `title`) | `knowledge:manage` |
| GET, DELETE | `/api/v1/knowledge/documents/{document_id}` | `knowledge:read`, `knowledge:manage` |
| GET, POST | `/api/v1/knowledge/documents/{document_id}/versions` (POST: multipart `file`) | `knowledge:read`, `knowledge:manage` |
| POST | `/api/v1/knowledge/versions/{version_id}/retry` | `knowledge:manage` |
| GET | `/api/v1/knowledge/versions/{version_id}/chunks` | `knowledge:read` |
| POST | `/api/v1/knowledge/query` | `knowledge:query` (generative answers also need `model:invoke`, checked by the gateway) |

- **Uploads:** at most 20 MiB; PDF, DOCX, Markdown, text, HTML, CSV, detected from the content. `201` creates a
  document or version; `200` with `deduplicated: true` returns the existing one for identical content. Problem
  codes: `415 unsupported_type`, `400 content_mismatch | unsafe_content | corrupt_file | empty_file`,
  `413 payload_too_large`, `503 object_store_unavailable`.
- **Ingestion status:** each version reports `status` (`pending | processing | ready | failed`), `stage`,
  `progress` (0–100), `attempts`, and on failure `error_code` and `error_message`. Clients poll; failed
  versions can be retried (`409 not_retryable` otherwise).
- **Query:** `mode` is `generative` (answer through the LLM gateway, optional `model`, `max_tokens`,
  `reasoning_effort`) or `extractive` (quoted passages, no model). The response has `status`
  (`answered | insufficient_evidence`), `answer`, `citations` (document ID and title, filename, version ID and
  number, chunk ID and index, section, page, passage, score), all retrieved `sources`, `model`, `usage`,
  `warnings`, and retrieval details. Gateway problems are passed on (`402 budget_exceeded`, `403`, and `409`
  when no model is eligible).
