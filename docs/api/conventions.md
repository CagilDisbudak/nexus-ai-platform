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

Side-effecting commands listed in DIST-001 accept `Idempotency-Key` (1–255 characters). The server stores the
key per organization and principal (user or API key) with a SHA-256 fingerprint of the canonical request body:
same key and fingerprint → the original resource is returned with `200` and `Idempotent-Replay: true`; same
key with a different fingerprint → `409 idempotency_conflict`; concurrent duplicates race on a database unique
constraint and the loser returns the winner's resource. Implemented for execution submission
(`POST /api/v1/agents/executions`); records live as long as the execution they point to (retention policies:
Phase 11).

## Request limits and rate limits

- Request bodies above `NEXUS_MAX_REQUEST_BYTES` (default 1 MiB for JSON APIs) are rejected with `413`.
- Rate limits (Redis-backed counters): login 10/min per IP and 5/min per email, registration 5/hour per IP,
  refresh 30/min per IP, authenticated API traffic 600/min per principal. Exceeding a limit returns `429` with
  `Retry-After`.

## Streaming (Phase 2+)

- Server-to-client streams use SSE (`text/event-stream`). The dashboard reads them with `fetch` and a stream
  reader, so the normal `Authorization` header is sent and access tokens never appear in URLs (`EventSource`
  cannot send headers, so it is not used).
- Streams of persisted events (the execution timeline) carry an `id:` per event. IDs are **opaque cursors**:
  clients send the last one back as `Last-Event-ID` (or `?after=`) to resume and must not parse or compare
  them. Keep-alive comments (`: keep-alive`) arrive every 15 seconds of silence; an `end` event closes the
  stream.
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

## Phase 6 endpoint catalog (repositories, sandboxes, Agentic SDLC)

| Method | Path | Permission |
|---|---|---|
| GET, POST | `/api/v1/knowledge/repositories?workspace_id=…` (POST: JSON `source` git/sample, or multipart archive ≤ 50 MiB → 202) | `repository:read`, `repository:manage` |
| GET, DELETE | `/api/v1/knowledge/repositories/{id}`; POST `/sync`; GET `/versions` | `repository:read`, `repository:manage` |
| GET | `/tree`, `/files?path=`, `/symbols?kind=&q=&path=`, `/graph?level=file|symbol&focus=&depth=`, `/impact?path=|symbol_id=`, `/summary`, `/archive?version_id=` | `repository:read` |
| POST | `/api/v1/knowledge/repositories/{id}/search` (`query`, `top_k`) | `repository:read` |
| GET, POST | `/api/v1/sandboxes?workspace_id=&execution_id=` (POST idempotent per execution: 201 created, 200 existing, 409 `sandbox_creating`) | `repository:read`, `sandbox:execute` |
| GET | `/api/v1/sandboxes/{id}`, `/tree`, `/files?path=`, `/diff`, `/runs` | `repository:read` |
| PUT, POST, DELETE | `/api/v1/sandboxes/{id}/files`, `/patch`, `/runs` (`tests`, `security_scan`, `diff`, `commit`), `DELETE /{id}` | `sandbox:execute` |
| POST | `/api/v1/agents/defaults?workspace_id=…&set=sdlc` | `agent:configure` |
| POST | `/api/v1/agents/executions` with `context.repository_id` (checked: `400 unknown_repository`) | `agent:execute` |
| GET | `/api/v1/agents/executions/{id}/report` | `agent:read` |

- **Reads** use a repository's current (newest ready) version unless `version_id` is given; `409 repository_not_ready`
  otherwise. Graph and impact edges carry `provenance` (`static` or `inferred`) and `confidence`.
- **Sandbox problems:** `400 invalid_path` (traversal, absolute, `.git`), `400 patch_failed`, `409 sandbox_not_ready`
  (destroyed or expired), `409 sandbox_conflict` (another repository or version for the same execution). Run output is
  untrusted text, capped per stream.

## Phase 5 endpoint catalog (control plane: approvals, service accounts, invitations)

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/organizations/{org_id}/approvals` (`status`, `workspace_id`, `execution_id`) | `approval:read` (only those workspaces) |
| GET | `/api/v1/organizations/{org_id}/approvals/{id}` (with `decisions` and `can_decide`) | `approval:read` |
| POST | `/api/v1/organizations/{org_id}/approvals/{id}/approve`, `/reject`, `/request-changes` (`comment`; required for reject and changes) | `approval:approve`, signed-in person, separation of duties |
| POST | `/api/v1/organizations/{org_id}/approvals/{id}/cancel` | the requester or an approver |
| GET, POST | `/api/v1/organizations/{org_id}/service-accounts` | `service_account:read`, `service_account:manage` |
| GET, PATCH | `/api/v1/organizations/{org_id}/service-accounts/{id}`; POST `/disable`, `/enable` | `service_account:read`, `service_account:manage` |
| GET, POST, DELETE | `/api/v1/organizations/{org_id}/service-accounts/{id}/role-assignments[/{assignment_id}]` | `service_account:read`, `service_account:manage` (no escalation) |
| GET, POST, DELETE | `/api/v1/organizations/{org_id}/service-accounts/{id}/api-keys[/{key_id}]` (secret shown once) | `service_account:read`, `service_account:manage` |
| GET, POST | `/api/v1/organizations/{org_id}/invitations`; POST `/invitations/{id}/revoke` | `member:manage` |
| GET | `/api/v1/invitations/{token}` (organization name, masked email, expiry, status) | public |
| POST | `/api/v1/invitations/{token}/accept` | signed-in person with the invited email |

- **Approval problems:** `403 human_decision_required` (API keys and service accounts), `403 separation_of_duties`,
  `409 invalid_transition` with `approval_status` (already decided or expired). Delegation tokens are refused (`401`) on
  public endpoints.
- **Registration:** `POST /api/v1/auth/register` accepts `invitation_token` (required in `invite_only` mode).
- **Internal (services only):** `POST /internal/v1/approvals`, `GET /internal/v1/approvals/{id}`,
  `POST /internal/v1/approvals/{id}/consume`, `POST /internal/v1/approvals/{id}/cancel` (ADR-0028).

## Phase 5 endpoint catalog (MCP hub)

The edge routes `/api/v1/integrations/` to the MCP hub. Resources belong to one workspace.

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/integrations/stdio-servers?workspace_id=…` (operator allowlist) | `integration:read` |
| GET, POST | `/api/v1/integrations/servers?workspace_id=…` (POST discovers the tools) | `integration:read`, `integration:manage` |
| GET, PATCH, DELETE | `/api/v1/integrations/servers/{server_id}` (PATCH `credential: null` clears it) | `integration:read`, `integration:manage` |
| POST | `/api/v1/integrations/servers/{server_id}/discover` | `integration:manage` |
| POST | `/api/v1/integrations/servers/{server_id}/check` | `integration:read` |
| GET | `/api/v1/integrations/tools?workspace_id=…&server_id=…` | `integration:read` |
| GET | `/api/v1/integrations/tools/catalog?workspace_id=…` (enabled tools, as agents see them) | `integration:read` |
| GET, PATCH | `/api/v1/integrations/tools/{tool_id}` (review: `enabled`, `risk_category`, `approval_required`, limits) | `integration:read`, `integration:manage` |
| POST | `/api/v1/integrations/tools/invoke` | `tool:execute_read` (read-only) or `tool:execute_write` |
| GET | `/api/v1/integrations/invocations?workspace_id=…&execution_id=…` | `integration:read` |

- **Invoke:** body `{workspace_id, tool: "<server key>/<tool name>", arguments, approval_id?, context: {execution_id,
  call_key, agent_key, evidence}}`. Problems: `404 tool_not_found`, `409 tool_disabled`, `400 invalid_arguments`,
  `403 permission_denied`, `409 approval_required` (with `approval: {id, status, action_hash, expires_at}`), the
  approval problems of ADR-0028 (`approval_pending`, `approval_rejected`, `approval_changes_requested`,
  `approval_expired`, `approval_cancelled`, `approval_already_used`, `approval_mismatch`, with `decision_comment`),
  `504 tool_timeout`, `502 server_unavailable`. The response's `content` is untrusted text from the tool.
- **Servers:** `400 server_url_not_allowed` (SSRF rules), `400 stdio_server_unavailable`, `409 server_key_taken`.
  Credentials are write-only: responses carry `has_credential`, `credential_header`, and `credential_hint`.

## Phase 4 endpoint catalog (agent engine)

The edge routes `/api/v1/agents` (and everything below it) to the agent engine, without response buffering.
Every resource belongs to one workspace; a caller outside it receives `404`, a member without the permission
`403`. Errors are RFC 9457 problem details with status `400` for validation errors (the generated OpenAPI
document still lists FastAPI's default `422`, see TASKS.md known issues).

| Method | Path | Permission |
|---|---|---|
| GET, POST | `/api/v1/agents?workspace_id=…` | `agent:read`, `agent:configure` |
| POST | `/api/v1/agents/defaults?workspace_id=…` (Supervisor and Research, idempotent) | `agent:configure` |
| GET, PATCH, DELETE | `/api/v1/agents/{agent_id}` (DELETE archives) | `agent:read`, `agent:configure` |
| GET, POST | `/api/v1/agents/{agent_id}/versions` | `agent:read`, `agent:configure` |
| POST | `/api/v1/agents/skills/validate` | any authenticated caller |
| GET, POST | `/api/v1/agents/skills?workspace_id=…` | `agent:read`, `agent:configure` |
| GET | `/api/v1/agents/skills/catalog?workspace_id=…` | `agent:read` |
| POST | `/api/v1/agents/skills/catalog/{name}/install?workspace_id=…` | `agent:configure` |
| GET | `/api/v1/agents/skills/{skill_id}` | `agent:read` |
| GET, POST | `/api/v1/agents/skills/{skill_id}/versions` | `agent:read`, `agent:configure` |
| GET | `/api/v1/agents/skills/{skill_id}/versions/{version_id}` (with `skill_md` and file contents) | `agent:read` |
| GET, POST | `/api/v1/agents/executions` (POST: `Idempotency-Key`) | `agent:read`, `agent:execute` + `model:invoke` |
| GET | `/api/v1/agents/executions/{id}` (children, tool invocations, artifacts, skills) | `agent:read` |
| GET | `/api/v1/agents/executions/{id}/events` (`after`, `limit`) | `agent:read` |
| GET | `/api/v1/agents/executions/{id}/stream` (SSE) | `agent:read` |
| POST | `/api/v1/agents/executions/{id}/cancel`, `/pause`, `/resume`, `/retry` (root executions only) | `agent:execute` |
| GET, POST | `/api/v1/agents/memory?workspace_id=…` (`status`, `kind`, `q`, `include_expired`) | `memory:read`, `memory:manage` |
| POST | `/api/v1/agents/memory/{memory_id}/review` (`approve` or `reject`) | `memory:manage` |
| DELETE | `/api/v1/agents/memory/{memory_id}` | `memory:manage` |
| GET | `/api/v1/agents/memory/export?workspace_id=…` (JSON attachment) | `memory:read` |

- **Agent configuration** (`config`): `system_prompt`, optional `model` alias, `temperature`,
  `max_output_tokens`, `reasoning_effort`, `max_iterations` (≤ 50), `timeout_seconds` (≤ 3600), `tools`,
  `sub_agents` (require `delegate_to_agent`), `skills` (skill version IDs), `knowledge_base_ids`, `memory`
  (`recall_at_start`, `max_recalled`), `output_schema` (JSON Schema), `token_budget`, `cost_budget_usd`, and
  `retry.max_model_retries`. Responses include `effective_tools` with tools that skills requested but the agent
  does not grant.
- **Execution errors** (`error_code`): `iteration_limit`, `deadline_exceeded`, `budget_exceeded` (the
  execution tree's token or cost budget, or a gateway budget; the message says which), `cancelled`,
  `output_schema_violation`, `no_eligible_model`, `permission_denied`, `delegation_expired`,
  `delegation_revoked`, `delegation_unavailable`, `internal_error`, or another gateway problem code.
- **Controls:** `pause` applies to queued or running executions and takes effect between steps; `resume` and
  `retry` are allowed only for the original requester and continue from the last checkpoint with a fresh
  delegation; invalid transitions return `409 invalid_transition`.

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

## Phase 7 endpoint catalog (retrieval strategies, RAG Playground, evaluations)

| Method | Path | Permission |
|---|---|---|
| GET | `/api/v1/knowledge/strategies?workspace_id=…` (availability of each strategy here) | `knowledge:query` |
| POST | `/api/v1/knowledge/playground` (1–8 strategies on one question) | `knowledge:query` (+ `model:invoke` at the gateway for model calls) |
| POST | `/api/v1/knowledge/query` gains `strategy` and `rerank` (409 `strategy_unavailable`) | `knowledge:query` |
| GET, POST | `/api/v1/knowledge/evaluations/datasets?workspace_id=…`; POST `/datasets/import` (multipart JSON, JSONL, CSV) | `evaluation:read`, `evaluation:manage` |
| GET, PATCH, DELETE | `/api/v1/knowledge/evaluations/datasets/{id}`; GET, POST `/items`; DELETE `/items/{item_id}` | `evaluation:read`, `evaluation:manage` |
| POST | `/api/v1/knowledge/evaluations/samples/banking-policies` (installs `examples/rag-benchmark`) | `evaluation:manage` + `knowledge:manage` |
| GET, POST | `/api/v1/knowledge/evaluations/runs?workspace_id=…` (POST → 202, queued) | `evaluation:read`, `evaluation:manage` + `knowledge:query` |
| GET, DELETE | `/api/v1/knowledge/evaluations/runs/{id}`; GET `/results?strategy=`; GET `/export?format=json|csv` | `evaluation:read`, `evaluation:manage` |
| POST | `/api/v1/knowledge/evaluations/runs/{id}/cancel`, `/resume` (requester only) | `evaluation:manage` |
