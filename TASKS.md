# TASKS

Status legend: `[x]` done and verified · `[~]` in progress · `[ ]` not started · `[!]` blocked (see notes)

**Current phase:** All phases (0–11) implemented (2026-12-08). Completion status: [docs/completion-report.md](docs/completion-report.md).
**Repository:** https://github.com/CagilDisbudak/nexus-ai-platform (private).
**Last updated:** 2026-12-08

## Open items (follow-ups, not blocking the release)

1. **Real-model verification:**
   - the full Agentic SDLC run (Phase 6, DEMO-001);
   - the model-based retrieval strategies and the LLM judge (Phase 7).

   Both need more memory than the development machine has free.
2. **Load testing (Phase 11, acceptance criterion 2):** deferred by the user. The scenario is in
   `tests/load/locustfile.py` and the method in `docs/operations/load-testing.md`.
3. **Follow-ups from the hardening evaluation:**
   - PostgreSQL row-level security for the audit, approval, and memory tables;
   - OIDC single sign-on;
   - restricted egress;
   - network policies verified on a CNI that enforces them.
4. **Pending user decision:** the `Security / Dependency review` job fails with HTTP 403 on this private repository.

---

## Phase 11 — Production hardening and release (Done, 2026-12-08)

- [x] Helm chart `deploy/helm/nexusai`: `helm lint` passes; installed on kind 1.37 with 16 pods ready, edge returned
      200, and a registration returned 201. ADR-0044 and `docs/operations/kubernetes.md`.
- [x] Security hardening evaluation (`docs/security/hardening-evaluation.md`).
- [x] License inventory (`docs/legal/`).
- [x] Dashboard redesign: shell, command palette, Turkish localization, new overview (ADR-0045, by the user).
- [x] README GIFs (`e2e/readme-gifs.spec.ts`, `e2e/support/demo-overlay.js`, `scripts/make-readme-gifs.sh`): four
      captioned stories with a visible cursor and a real local model (2026-12-09), and all 27 screenshots
      refreshed in the new design. The model-based screenshots use Qwen 3.6 35B-A3B in LM Studio, and the workflow
      screenshots use the enterprise profile (2026-12-08).
- [x] Completion report against brief §37 (`docs/completion-report.md`).
- [!] Load test: the scenario is written, but measurement was deferred by the user.

## Phase 0 — Architecture and planning (Done, 2026-12-05)

- [x] Inspect repository (contained only `development.txt` and `rules.txt`; not a Git repository)
- [x] Inspect tools and host (Apple M-series arm64, 32 GB RAM; Docker 29.10 / Compose 5.8; uv 0.13.13;
      Node 26.10 / pnpm 10.34; no JDK; LM Studio CLI with local models; Docker VM limited to ~7.7 GB and
      shared with other projects; ports 3000, 5173, 5432, 6379, 8000, 8800–8808, 9090 already in use)
- [x] Verify technology versions and compatibility (PyPI, npm, Docker Hub) → ADR-0013
- [x] `REQUIREMENTS.md`, `ARCHITECTURE.md`, `ROADMAP.md`, `TASKS.md`, `AGENTS.md`, `CLAUDE.md`
- [x] ADRs 0001–0013 and ADR index mapped to brief §32
- [x] Data model (`docs/architecture/data-model.md`), event contracts, API conventions
- [x] Technology responsibility matrix (ARCHITECTURE.md §8)
- [x] Identity and access design (`docs/security/identity-and-access.md`), `SECURITY.md`
- [x] Acceptance criteria for every phase (ROADMAP.md)

## Phase 1 — Foundation (Done, 2026-12-05)

### A. Monorepo foundation
- [x] `git init` (no commits without authorization), `.gitignore`, `.editorconfig`, `.gitattributes`, `.dockerignore`
- [x] uv workspace (`pyproject.toml`, `uv.lock`), Ruff/mypy/pytest configuration
- [x] `packages/nexus-testing` pytest plugin: Testcontainers PostgreSQL with Docker Desktop socket detection
- [x] `.env.example`, `scripts/bootstrap-env.sh`, `Makefile`, `.pre-commit-config.yaml`
- [x] `LICENSE` (MIT), `CONTRIBUTING.md`, `CHANGELOG.md`, `README.md` (README finalized after dashboard integration)

### B. Control plane core (`apps/control-plane`)
- [x] Typed configuration (pydantic-settings) with environment-specific validation
- [x] Settings: security headers, CORS, request size limits, Redis cache, DRF, drf-spectacular
- [x] Structured logging (structlog), correlation ID middleware, request context
- [x] RFC 9457 exception handler, pagination classes
- [x] Health endpoints (`/health/live`, `/health/ready`, `/api/v1/system/health`)
- [x] UUIDv7 ID generator

### C. Identity (`accounts`)
- [x] User model (email login, Argon2id), AuthSession, RefreshToken
- [x] RS256 key management (file / development auto-generation), JWKS endpoint
- [x] Register, login, refresh (rotation + reuse detection + leeway), logout
- [x] `/users/me` (get/update), password change (revokes other sessions), sessions list/revoke
- [x] Throttling for authentication endpoints; Origin check for cookie endpoints
- [x] Session/token purge management command

### D. Tenancy and IAM (`tenancy`, `iam`)
- [x] Organization, OrganizationMembership, Workspace (data classification, default workspace)
- [x] Permission catalog, system roles, post-migrate synchronization
- [x] RoleAssignment with scope constraints; effective-permission evaluation with per-request cache
- [x] Organization CRUD (create provisions default workspace + admin assignment)
- [x] Members: list, add by email with role assignments, remove/leave; last-admin protection (row lock)
- [x] Role assignments: list, create (escalation check), delete
- [x] Workspaces: list (filtered by access), create, get, update
- [x] API keys: create (scopes ⊆ permissions), list, revoke; authentication class; expiry
- [x] Roles and permissions read endpoints; `create_platform_admin` management command

### E. Audit (`audit`)
- [x] AuditEvent model, recorder service with redaction and integrity HMAC
- [x] Immutability: ORM guard + PostgreSQL trigger (purge bypass setting)
- [x] Audit query endpoint with filters and cursor pagination
- [x] `verify_audit_integrity` and `purge_audit_events` management commands

### F. Backend tests
- [x] Authentication flows, token rotation/reuse, revocation, throttling
- [x] Authorization matrix, escalation prevention, last-admin protection (including concurrency)
- [x] Cross-tenant isolation for every endpoint
- [x] Audit immutability (ORM and trigger) and integrity verification
- [x] Query-count tests for list endpoints; OpenAPI schema generation
- [x] Coverage ≥ 80% for `accounts`, `tenancy`, `iam`, `audit` (measured: 94% overall, 114 tests, 2026-12-05)

### G. Dashboard (`apps/dashboard`)
- [x] Vite + React + TypeScript + Tailwind + shadcn/ui primitives, theme (dark default, light optional)
- [x] API client (problem details, correlation IDs, single-flight refresh), auth store (memory)
- [x] Login, register, onboarding (create organization)
- [x] App shell: sidebar (implemented modules only), organization/workspace switchers, user menu
- [x] Overview (real data), workspaces, members and role assignments, roles, API keys, audit log, sessions/security
- [x] Vitest component tests; Playwright end-to-end test (register → create org → open workspace)

### H. Containers and environment
- [x] Control plane Dockerfile (multi-stage, non-root, healthcheck) — verified running in Compose
- [x] Dashboard Dockerfile (NGINX unprivileged, read-only root filesystem verified) and edge image
- [x] `compose.yaml` core services — `make up` from empty volumes verified (exit 0, all services healthy)
- [x] Edge NGINX config (routing, headers, size limits); PostgreSQL provisioning (role + database per owner)

### I. CI and quality
- [x] GitHub Actions: backend (lint, types, tests with PostgreSQL), frontend (lint, types, tests, build),
      images, OpenAPI drift, Bandit, Trivy (fs + images), dependency review, end-to-end — actions pinned to SHAs;
      first run on GitHub (2026-12-05): all jobs passed
- [x] Dependabot configuration (uv, npm, Docker, GitHub Actions)
- [x] Pre-commit hooks (config validated; hooks run once files are tracked)

### J. Documentation and acceptance
- [x] README quick start and status (real screenshots); OpenAPI export; docs updated to match implementation
- [x] Verify Phase 1 acceptance criteria (ROADMAP.md) and record results — all 10 met (GitHub Actions green on 2026-12-05)

---

## Phase 2 — LLM gateway (Done, 2026-12-06)

Design decisions (recorded in ADRs 0014–0017):
- `services/llm-gateway` (FastAPI, SQLAlchemy 2.1 async + Alembic, psycopg 3) owns database `nexus_gateway`.
- Authorization: the gateway forwards the caller's bearer token/API key to the control plane's
  service-authenticated `POST /internal/v1/authorize` (single source of truth for sessions, keys,
  permissions, workspace data classification); decisions cached ≤30 s (documented revocation delay).
- Audit: gateway writes audit events to a transactional outbox in its own database; a relay delivers them to
  the control plane's idempotent `POST /internal/v1/audit-events` (deduplicated by event ID).
- LiteLLM SDK only (never the LiteLLM Proxy); `LITELLM_LOCAL_MODEL_COST_MAP=True` to prevent network fetches
  at import. Compromised LiteLLM releases 1.82.7/1.82.8 are absent from PyPI; pin 1.112.2.
- Providers: openai, anthropic, gemini, bedrock (config only; verified in P10), ollama, lm_studio,
  openai_compatible, deterministic (in-process, labeled `simulated`, fault injection for DEMO-005).
- Each provider declares `is_local` and `max_data_classification`; candidates above the workspace's
  classification are excluded before routing and fallback (LLM-006).
- Routing: explicit model alias (+ fallbacks) or strategy (priority, lowest_latency, lowest_cost,
  highest_quality) with `local_only` / `approved_only` constraints.
- Resilience: retries with exponential backoff + full jitter for retryable errors, per-provider circuit
  breaker (in-process), per-model RPM limiter, no fallback after the first streamed token.
- Budgets: organization/user budgets per period; reservation with `SELECT … FOR UPDATE` before the provider
  call, settlement with actual usage, release on failure, sweeper for stale reservations.
- Credentials: AES-256-GCM with a key from `NEXUS_GATEWAY_ENCRYPTION_KEY`, AAD bound to organization and
  provider IDs, never returned by the API.

### A. Control plane (done)
- [x] Permissions `model:read`, `model:configure`, `model:invoke`, `usage:read` + role mapping
- [x] Service-token authentication for `/internal/v1/*`; `POST /internal/v1/authorize`; `POST /internal/v1/audit-events`
- [x] Tests (token types, revoked sessions, non-members, wrong service token, audit dedup) — 126 control-plane tests pass
- [x] Workspace access rule: any workspace-level permission grants addressability (fixes API keys with only `model:invoke`)
- [x] Shared `packages/nexus-common` (uuid7, logging, redaction); control plane re-exports for migration compatibility

### B–D. Gateway implementation (done)
- [x] `services/llm-gateway/src/nexus_gateway`: config, context, middleware, errors, db, models, Alembic migration `0001`,
      CLI (`nexus-llm-gateway migrate|serve|makemigration`)
- [x] security: AES-256-GCM credentials (`security/crypto.py`), SSRF checks (`security/outbound.py`),
      control-plane authorizer with TTL cache (`security/authz.py`); audit outbox + relay (`audit.py`)
- [x] providers: types, deterministic (fault injection), LiteLLM adapter, registry, discovery/capability detection
- [x] resilience (circuit breaker, retry policy, RPM limiter, latency EWMA), routing (classification enforcement),
      budgets (reserve/settle/release/sweep), service (complete + SSE stream), API routers, app factory
- [x] Tests: crypto, deterministic, resilience, routing, budgets (incl. concurrency), API (providers/models/budgets/
      usage/chat/stream/fallback/circuit), LiteLLM over real HTTP, outbox relay, authorizer — 70 tests, 84% coverage
- [x] Reasoning control (found during LM Studio verification): `reasoning_effort` (request + model default,
      migration `0002`), reasoning tokens reported, warning when hidden reasoning exhausts `max_tokens`

### E. Integration and verification
- [x] Compose (gateway, migrate job, provisioning, host access to LM Studio/Ollama), edge routing (unbuffered SSE), CI jobs
- [x] End-to-end through the edge with real control-plane authorization; gateway audit events reach the control-plane
      audit log via the outbox (2026-12-05)
- [x] Real LM Studio inference (Qwen 3.6 35B-A3B on host port 1235): JSON and streaming responses, real token usage,
      operational-estimate cost, reasoning control (2026-12-06; latency dominated by host memory pressure — 12 GB swap)
- [x] ADRs 0014–0017; architecture, API conventions, identity and access, data model updated
- [x] Backend tests re-run after reasoning control (2026-12-06): control plane 126 passed (94%), gateway 70 passed (83%)
- [x] Dependabot's uv updates failed (no `.python-version`, so Python 3.15.2 was resolved); fixed with `.python-version`
      (`3.13`). Its npm TypeScript 7 attempt failed because the exact `prettier 3.10.2` pin is younger than
      Dependabot's 3-day minimum release age (resolves itself).
- [x] Dashboard: model providers and models, streaming Playground (routing, fallbacks, reasoning control,
      simulated labels), LLM usage and budgets, overview AI gateway card; 55 Vitest tests
- [x] Gateway API fixes found while building the dashboard: PATCH `null` clears clearable fields and is rejected
      elsewhere (was silently ignored); usage listing `?days=`; daily buckets in UTC (connection time zone + query);
      catalog reports `approved`; provider names trimmed with blank names rejected. Budgets counting operational
      estimates is intended and now documented (ADR-0017). Gateway: 72 tests, 83% coverage
- [x] Playwright through the edge: `onboarding` and `llm-gateway` specs pass; opt-in `lm-studio` spec passed against
      LM Studio (Qwen 3.6 35B-A3B, host port 1235): first request after loading 30.5 s to first token, warm
      requests ~0.5 s
- [x] README (status, local-model guide, screenshots including a real LM Studio answer), CHANGELOG, ROADMAP
      verification table (all five criteria met), API conventions (PATCH semantics, usage filters, catalog)
- [x] Draft PR #2 (`feat/phase-2-llm-gateway` → `main`): the first run caught two Bandit findings in the gateway
      (B104: the CLI now binds 127.0.0.1 by default and the image passes `--host 0.0.0.0`; B311: outbox jitter marked
      `nosec`). CI on `fab0163`: all 8 jobs green, including gateway tests, gateway image scan, and Compose + Playwright
      E2E (2026-12-06). Local `make security` equivalent: Bandit clean; Trivy clean for lockfiles, Dockerfiles, and the
      llm-gateway image
- [ ] Merge PR #2 to `main` (needs the user's confirmation)

Deferred from Phase 2 (documented): response caching (LLM-010, SHOULD), active periodic provider health checks
(passive circuit/latency health and on-demand tests exist), shared breaker state across replicas, live verification
of OpenAI/Anthropic/Gemini/Bedrock (no credentials), context summarization and memory selection (Phase 4).

## Phase 10 — AWS integration (Done, untested against AWS, 2026-12-07)

ADR-0043. Gateway `providers/bedrock.py` (region, IAM/API key, ListFoundationModels discovery); knowledge
`BedrockEmbedder` + classification gate in `api/deps.authorize`; agents `nexus_agents/aws.py` (Bedrock Agents,
AgentCore Runtime/Memory); `infrastructure/terraform/aws` (IAM only, not applied, not validated); `docs/cloud/aws.md`.
Tests: gateway `test_bedrock.py` (2), knowledge `test_bedrock_embeddings.py` (1), agents `test_aws.py` (3).

## Phase 9 — Observability (Done, 2026-12-07)

ADRs 0040 (telemetry pipeline), 0041 (Langfuse), 0042 (SLIs/SLOs/dashboards).
- [x] `nexus_common/telemetry.py` (OTLP tracer, `RedactingExporter`, `add_trace_ids`, `execution_trace`),
      `nexus_service/observability.py` (FastAPI/httpx/SQLAlchemy/Celery instrumentation, `/metrics`, HTTP metrics via
      `RequestContextMiddleware`), `nexus_service/db_metrics.py` (database-measured gauges/summaries).
- [x] Gateway generation spans + LLM metrics (`nexus_gateway/telemetry.py`); agent tool spans and
      `agent.execution.run` under the execution trace; knowledge retrieval/Qdrant metrics; workflow job/Kafka lag
      metrics; hub/agents/knowledge/worker DB metrics; control plane Django tracing, multiprocess metrics, DB gauges.
- [x] `observability` profile: collector (redaction + Langfuse filter pipeline, optional LangSmith overlay),
      Prometheus (+ SLO rules, alerts), Grafana (generated dashboards), Jaeger, postgres-exporter (`nexus_monitor`),
      RabbitMQ prometheus plugin, Langfuse 4.94 + ClickHouse + Redis + S3 bucket job; `make up-observability`; ports
      8312–8315; `.env` derives `NEXUS_LANGFUSE_OTLP_AUTH`.
- [x] Tests: `services/llm-gateway/tests/test_telemetry.py` (6). Live: `scripts/verify_observability.py` passed (trace =
      execution ID across 4 services, logs, usage records, Langfuse observations, Prometheus).
- Limitations: observability + enterprise exceed the 12 GB VM (verified separately); LangSmith not verified; no
  Grafana screenshots added.

## Phase 8 — Enterprise distributed workflows (Done, 2026-12-07)

Branch `feat/phase-8-workflows`. Requirements WF-001..004, BPM-001..004, DIST-001..003/006..009, UI-007, DEMO-003,
DEMO-006, feature flags (deferred from P1). Acceptance: (1) a long-running workflow survives restarts of the bridge,
agent engine, and workers without duplicating an approved external operation; (2) outbox events published at least
once, consumed exactly once in effect; (3) saga failures run documented compensations, irreversible effects reported.

**Decisions (ADR-0036 workflows on Flowable, ADR-0037 Kafka events and dead letters, ADR-0038 saga, ADR-0039 feature
flags):**
- One business engine: visual workflows (React Flow) are validated and compiled to BPMN by the control plane and run
  on Flowable in `workflow-bridge` (Spring Boot, own DB `nexus_flowable`). No Python workflow interpreter. Agent nodes
  start LangGraph executions (agent engine); everything else is BPMN: Condition/Switch → exclusive gateway on a
  variable computed by a worker, Parallel/Join → parallel gateways, Delay → timer, Subworkflow → call activity, Error
  Handler → boundary error event, Human Approval → NexusAI approval center (one policy place, ADR-0028).
- Conditions and Transform use a constrained expression language parsed and evaluated in Python (no `eval`; AST
  allowlist): literals, variables, comparison, boolean ops, arithmetic, membership, a few pure functions. Generated
  BPMN gateway conditions only compare worker-set variables (fixed templates, never user text).
- Workflow definitions, versions (optimistic locking via `revision`), and feature flags live in `nexus_control`
  (ARCHITECTURE data ownership). Publishing compiles and deploys to the bridge; instances are started through the
  control plane.
- Python external worker service `services/workflow-worker` (`nexus_workflows`): fetch-and-lock Flowable external
  jobs, run node handlers (LLM, Agent, Supervisor, RAG, MCP tool, HTTP request with SSRF guard, Transform, Notification,
  Code Analysis, Sandbox Execution, Evaluation, Human Approval, condition evaluation), idempotency keys derived from
  process instance + activity + attempt-independent ids, results recorded before completing the job (crash → replay
  returns the recorded result, never a second external write). Credentials: delegation token per instance (TTL up to
  the control plane's max) — long waits documented.
- Kafka (enterprise): outbox relays publish domain events (DIST-003 envelope, topics per aggregate type, key =
  aggregate ID); consumers record processed event IDs; dead letters stored with reason and retry history; authorized
  replay. Core profile: same envelope via the existing outbox → Celery path (documented).

**Detailed design (agreed in session, 2026-12-07):**
- Graph JSON: `{nodes: [{id, type, label, config, timeout_seconds, retry: {max_attempts, backoff_seconds}, on_error}],
  edges: [{id, source, target, kind: "next"|"case"|"error", case?}], inputs: [...], outputs: [...]}`; acyclic.
- Compilation (control plane `workflows/bpmn.py`): work nodes → Flowable external-worker service tasks
  (`flowable:type="external-worker"`, topic `nexus.<type>`); Condition → worker task setting `<node>_result` + exclusive
  gateway `${<node>_result == true/false}`; Switch → worker sets `<node>_branch`, gateway `${<node>_branch == '<case>'}`
  (case ids `[a-z0-9_]`); Parallel/Join → parallel gateways; Delay → timer catch (ISO-8601 duration); Subworkflow →
  call activity on the published process key; Error Handler → boundary error event on the source task (`error`
  edge); Human Approval → worker task `nexus.approval` (creates a NexusAI approval, stores `approval_id`) + message
  catch `approval_<node>` correlated by the control plane when the approval is decided (+ reconciliation sweep), then
  gateway on `<node>_decision`.
- Credentials: a run stores the starter's session or API key binding; the worker asks the control plane
  (`/internal/v1/workflow-runs/{id}/delegation`, service `workflow-worker`) for a fresh short delegation per job;
  revoked session/key or cancelled run stops the run. Unattended long runs: start with an API key.
- Worker idempotency: key = `workflow:{run}:{activity}`; external writes go through the hub/agent engine idempotency;
  the worker records each job result in its DB before completing the job, so redelivery replays the result.
- Flowable REST: process-api + external-job-api from the Flowable Spring Boot starters behind a service-token filter.

**Progress**
- [x] Expression language `nexus_common/expressions.py` (AST allowlist, limits) + `apps/control-plane/tests/test_expressions.py` (60 pass).
- [x] ADRs 0036 (workflows on Flowable), 0037 (Kafka events, dead letters), 0038 (saga), 0039 (feature flags); index updated.
- [x] Control plane `nexus_control/workflows/` (nodes catalog 21 types, validation, BPMN compiler, 5 templates, models +
      migration 0001, services with optimistic locking/idempotent runs/sync/cancel/pause, bridge client, views, internal
      worker endpoints `/internal/v1/workflow-runs/{id}` (+ `/delegation`, `/report`), feature flags API, permissions
      `workflow:read/manage/execute`, `feature_flag:manage`, `delegation.issue_bound`, httpx dependency, settings
      `workflow_bridge_url/token`; `workflow-worker` in approval service lists). Tests: test_expressions (60),
      test_workflow_graphs (25), test_workflows_api (8); control plane suite 309 passed; OpenAPI regenerated.
- [x] `services/workflow-bridge` (Spring Boot 3.5.16, Flowable 7.2.0 process REST + external-job REST, PostgreSQL,
      constant-time service-token filter for control-plane and workflow-worker tokens, non-root JRE image). Verified
      against a throwaway container: all 5 templates deploy; start is idempotent by business key; condition job →
      gateway; approval job → message `approval_<node>` correlation (`PUT /process-api/runtime/executions/{id}` action
      `messageEventReceived` with `<node>_decision`) → gateway → timer. Notes: `tenantId` must not be sent with
      `processDefinitionId` when starting; the next external job appears asynchronously (poll).
- [x] `services/workflow-worker` (`nexus_workflows`): config, models (job records, pending approvals, saga steps,
      processed events, dead letters, audit outbox) + Alembic `0001`, clients (Flowable external jobs and message
      correlation, control plane internal API, platform services with the run's delegation), 15 node handlers, engine
      (replay of recorded results, `Wait` without spending retries, retry policy with backoff + jitter, external writes
      never retried, error edge → BPMN error, otherwise saga compensation in reverse order + `failed` report),
      approval sweep, Kafka consumer (`aiokafka`, topic `nexus.approvals.v1`, envelope check, processed-event IDs,
      retries then dead letter), dead-letter API `GET /api/v1/workflow-dead-letters?workspace_id=`,
      `POST /{id}/replay|discard` (`workflow:manage` in the letter's workspace, audited), FastAPI app with background
      loops, CLI `nexus-workflows migrate|makemigration|openapi|serve`. `deliver_decision` returns an outcome
      (`not_waiting` → the event is retried, then dead-lettered; approvals of other kinds are ignored). Tests: 51 pass
      (engine, events + API, handlers), coverage 87 %; ruff, mypy, Bandit clean. The control plane's internal approval
      GET now includes `decisions` (comments reach the workflow).
- [x] Provisioning: `nexus_workflows` and `nexus_flowable` databases in `infrastructure/docker/postgres/provision.sh`
      (needs `NEXUS_WORKFLOWS_DB_PASSWORD`, `NEXUS_FLOWABLE_DB_PASSWORD` in `.env`/Compose — not wired yet).
- [x] Control plane `nexus_control/events` (DomainEvent outbox written in `approvals.services._transition` when
      `NEXUS_KAFKA_BOOTSTRAP` is set; `relay_domain_events` command with confluent-kafka, idempotent producer, backoff;
      migration `events/0001`); `test_domain_events.py` (8). Control plane suite 318+ pass.
- [x] Feature flags enforced: `workflows` in the workflow views (403 `feature_disabled`), `rag_playground` and
      `evaluations` in the knowledge engine (`authorize(feature=...)` → `ControlPlaneAuthorizer.feature_enabled`, cached,
      fails closed; FakeAuthorizer `disabled_features`); dashboard navigation hides disabled modules.
- [x] BPMN DI generated by the compiler from editor positions (bpmn-js draws it); test per template.
- [x] Compose (enterprise profile): `kafka` (apache/kafka 4.4.0 KRaft, internal only), `kafka-init` (topic
      `nexus.approvals.v1` ×3), `domain-event-relay`, `workflow-bridge` (fixed healthcheck: bash, not dash),
      `workflows-migrate`, `workflow-worker` (127.0.0.1:8311); `.env.example` + `make env` secrets; provisioning env;
      control plane gets `workflow-worker` token, bridge URL/token, Kafka bootstrap; edge route
      `/api/v1/workflow-dead-letters`; Makefile (typecheck/test/openapi/bandit) and CI (tests, images
      workflow-worker + workflow-bridge); every Python Dockerfile copies the new member's pyproject.
- [x] Dashboard: `lib/api/workflows.ts`; `features/workflows/` (gate with flags, list + create from template + dead
      letters with replay/discard, editor with node library/React Flow canvas/config panel/edge kinds/problems/
      save with revision conflict/publish/run dialog with idempotency key, versions with bpmn-js viewer, runs; run page
      with live node states, timeline, compensations, pause/resume/cancel; feature flags settings page); bpmn-js
      18.33.1 (bpmn.io license: watermark stays). Tests: graph.test.ts, workflows.test.tsx; frontend 182 pass, build ok.
- [x] Event envelope aligned with docs/architecture/event-contracts.md (`event_type`, `workspace_id`, `causation_id`,
      `subject`); `approval.decided` added to the catalog.
- [x] Live verification with `scripts/verify_workflows.py` on `make up-enterprise` (passed twice): AC1 restarts of the
      bridge, worker, and agent engine during both approvals, exactly one `notify_customer` notification, idempotent
      start; AC2 9/9 outbox events published and processed, no dead letters; AC3 a failing branch (HTTP flag off)
      compensated (`cancel_approval` → approval `cancelled`). Decisions reach waiting runs in about one second.
- [x] `e2e/workflows.spec.ts` (editor, validation, publish with bpmn-js, run, flags); screenshots 26 and 27
      (`readme-screenshots -g workflow`); README, CHANGELOG, ROADMAP verification table, ARCHITECTURE updated.
- [x] Gates (2026-12-07): Ruff, mypy strict (289 files), Bandit (one B406 false positive marked), OpenAPI check;
      backend tests: control plane 323 (92 %), gateway 73, knowledge 196 + 3 opt-in, agents 111, hub 56, demo 13,
      sandbox 51(+), worker 51 (87 %); Vitest 182; Playwright 8 passed + 3 opt-in skipped; Trivy fs clean (with
      `--offline-scan`: Maven Central answered 429 to the online scan; the only local finding is the git-ignored dev
      JWT key in `apps/control-plane/.nexus/`).
- [~] PR #10 open (commit `20c2a0a`); CI has not started: GitHub Actions reported a major outage on 2026-12-07
      (no runs created even after reopening the PR). Merge only after CI is green.

**Known limitations (Phase 8):** runs act for the starter (a session-started run stops at sign-out; use an API key for
long runs; service accounts cannot start runs); Kafka is a single node without authentication (development only);
external jobs are polled (~1 s per node) and hub approvals re-checked every 15 s; Flowable job lock expiry for very
long agent nodes is 1 h; compensation calls that fail are reported, not retried; there is no API to remove a
workspace flag override (set it to the organization value instead).

---

## Phase 7 — Advanced RAG and evaluation (Done, 2026-12-07)

Branch `feat/phase-7-advanced-rag`. Requirements RAG-001/002/004/006/008 (P7 parts), EVAL-001 to EVAL-004,
CODE-003 (Neo4j projection deferred from Phase 6).

**Decisions (ADR-0033 retrieval strategies and chunking, ADR-0034 lexical and graph indexes, ADR-0035 RAG
evaluation):**
- One strategy interface in `nexus_knowledge/retrieval/` (`run_strategy(ctx, key, question, params)` →
  passages, steps, usage, warnings). Keys: `classic`, `rerank`, `multi_query`, `rag_fusion`, `hybrid`,
  `self_rag` (labeled Self-RAG-inspired, not the trained model), `corrective` (knowledge-base only; external
  retrieval is not implemented), `graph`. Any strategy can rerank its candidates. Every hit is re-checked in
  PostgreSQL (tenant, knowledge base, current version).
- Reranker: fastembed cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (Apache-2.0, 80 MB), baked into the image;
  a labeled deterministic reranker for tests only.
- Lexical index: Elasticsearch (enterprise profile), one index with mandatory tenant and knowledge base filters,
  written by the ingestion pipeline when configured; plain REST over httpx (no client dependency).
- Graph index: Neo4j (enterprise profile, official driver). Document entity graph from a heuristic, model-free
  extractor (labeled as such) and the code graph projection with CODE-003 labels. Derived and rebuildable from
  PostgreSQL; every Cypher query filters organization and workspace.
- Chunking: `code` (Tree-sitter boundaries for source files) and `parent_child` (children are embedded, parents
  are returned as passages). `chunks.kind` and `chunks.parent_id`; `knowledge_bases.parent_chunk_size`.
- Evaluation: datasets and items, runs executed by the knowledge worker with a delegation token (the control
  plane's `NEXUS_DELEGATION_SERVICES` gains `knowledge-engine`), resumable per (item, strategy); deterministic
  metrics at document level (definitions in `evaluation/metrics.py`); LLM-as-a-judge metrics labeled with the
  judge model; CSV/JSON exports from stored records; `scripts/rag_eval.py`; sample benchmark
  `examples/rag-benchmark`.
- Live verification without a model: classic, rerank, hybrid, and graph with extractive answers cover AC1's "at
  least four strategies"; model-based strategies are verified at engine level with the fake gateway (no small
  local model is installed; the 16–20 GB models do not fit next to the stack).

**Progress**
- [x] Benchmark `examples/rag-benchmark` (subagent): 10 synthetic policy documents of a fictional bank, 30 labeled items
      (10 factual, 6 paraphrase, 5 lexical, 6 multi-hop, 3 unanswerable), `validate.py` passes; the transaction limits
      policy matches the banking-api daily-limit requirement (it doubles as the DEMO-001 policy knowledge base).
- [x] Schema: migration 0003 (chunk kind/parent, parent size, chunking strategies, evaluation tables, and the missing
      `code_repositories` version foreign keys from 0002); verified upgrade → downgrade → upgrade and no autogenerate
      drift on PostgreSQL 18.
- [x] Settings (reranker, lexical, graph, encryption key, evaluation limits); retrieval package
      (`retrieval/base.py`, `search.py`, `fusion.py`, `model_calls.py`, `rerank.py`, `strategies.py`, `searchers.py`);
      `answering.compose_answer`; `api/playground.py` (`GET /strategies`, `POST /playground`); `/query` gained `strategy`
      and `rerank`. Real cross-encoder checked locally (approval passage ranked first). Tests:
      `test_retrieval_strategies.py` (14), `test_evaluation_metrics.py` (10).
- [x] Chunking: `code` (Tree-sitter boundaries, symbol sections, source files accepted as documents) and `parent_child`
      (children embedded, parents returned with `matched_passage`); `test_advanced_chunking.py` (10). Image downloads
      the reranker at build time (`download-model`).
- [!] All three subagents (indexes, evaluation, dashboard) stopped on 2026-12-07 at the account's weekly usage limit
      (resets 2026-12-11 13:00 Istanbul); the lead continues their work directly. Their partial files were reviewed
      (no unsafe content) and kept where sound.
- [x] Evaluation backend: `evaluation/` (datasets parsing, references, scoring, judge — from the subagent; `delegation.py`,
      `runner.py`, `exports.py` — lead), `api/evaluations.py` (datasets, import, sample install, runs, results, cancel,
      resume, delete, export), Celery task `nexus_knowledge.run_evaluation` with a 20-minute budget per task (continues
      in a new task), sweeper requeues stale runs, `state.delegations`, `secrets_box.py`, encryption key required outside
      tests (`NEXUS_KNOWLEDGE_ENCRYPTION_KEY` in compose and `.env.example`; local `.env` updated with `make env`).
      `scripts/rag_eval.py` (setup, run, verify). `test_evaluation_api.py` (7): AC1 (4 strategies on the 30-item sample)
      and AC3 (JSON and CSV equal the API; `verify` passes and catches tampering), crash/resume, cancel, revoked
      delegation, judge (labeled; simulated judges give no scores), scoping. Control plane: `evaluation:read`/`manage`
      mirror the knowledge permissions; `knowledge-engine` added to `delegation_services`; 216 tests pass.
- [x] Indexes: `entities.py` (subagent draft, fixed), `lexical.py` (Elasticsearch REST), `graph_store.py` (Neo4j driver 6.4.1:
      entity graph, GraphRAG search, code graph projection), ingestion and code-indexing hooks (transient errors retry),
      `retrieval/searchers.py`, lifespan and readiness (reported, not gating), `rebuild.py` + CLI `rebuild-lexical` /
      `rebuild-graph`, compose `enterprise` profile (`elasticsearch:9.5.7`, `neo4j:2026.10.2-community` on
      127.0.0.1:8309/8310), `make up-enterprise`, `.env.example` passwords (local `.env` updated). `test_indexes.py` (8) against
      real Elasticsearch and Neo4j Testcontainers: isolation, BM25, GraphRAG ranking, ingestion → hybrid/graph, code graph
      projection counts equal PostgreSQL, rebuild. Knowledge suite: 196 passed, 3 opt-in skipped, 90% coverage.
- [x] Dashboard: RAG Playground tab on the Knowledge page (`playground-panel.tsx`), evaluations pages (`features/evaluations/`:
      datasets, sample install, import, new run, runs, run detail with summary, labeled judge table, results, JSON/CSV
      download), nav "Evaluations"; subagent edits to the ask panel, form, and upload kept. Vitest 173 passed.
- [x] Playwright `rag-evaluation.spec.ts` (benchmark → four-strategy run with the enterprise profile → JSON export →
      playground) and the full suite: 7 specs pass. README screenshots 24 (RAG Playground) and 25 (evaluation run).
      Live AC1 run: Classic R@5 0.963 / NDCG 0.953, Reranking and Hybrid R@5 0.981 / NDCG 0.969, GraphRAG R@5 0.370
      (heuristic entity graph); see ROADMAP Phase 7.
- [x] Fix found live: the knowledge engine image lacked `cryptography` (now declared).
- [x] ADR-0034, ADR-0035; ARCHITECTURE (5.6 flow, data ownership, ports 8309/8310, profiles), data model (Phase 7
      schema), API conventions (Phase 7 catalog), identity and access (evaluation permissions and delegation), event
      catalog, README, CHANGELOG, ROADMAP verification. OpenAPI re-exported.
- [x] PR #9 merged as `a1150f1`; CI fix during review: Bandit B101 (asserts in `rebuild.py`).
      Not verified with a real model: Multi-query, RAG-Fusion, Self-RAG-inspired,
      Corrective, generative evaluation answers, and the judge (no small local model installed).
- [ ] Docs, ADRs, verification, PR.

---

## Phase 6 — Code intelligence and Agentic SDLC (Done, 2026-12-06)

Decisions (to be recorded in ADRs 0030–0032):
- **ADR-0030 Sandbox runner:** new service `services/sandbox-runner` (package `nexus_sandbox`, DB `nexus_sandbox`) is
  the only component that creates sandboxes. It talks to the Docker Engine through a restricted socket proxy
  (`docker-proxy`, tecnativa/docker-socket-proxy, internal network only); sandboxes never see the proxy. Each sandbox is
  a container from `nexus/sandbox-python:local` (Python 3.13 + the sample repo's pinned dependencies + git + bandit):
  uid 10001, read-only root FS, tmpfs `/workspace` (256 MiB) and `/tmp`, `network_mode=none`, `cap_drop=ALL`,
  `no-new-privileges`, pids/memory/CPU limits, no host mounts, minimal env, labels `nexus.sandbox=…`, TTL (default 30 min)
  with a reaper that only touches its own labeled containers. Commands are allowlisted (`tests`, `security_scan`,
  `diff`, `commit`), each with a timeout. Dependencies only from the image (no network installs). Production multi-tenant
  use needs an additional boundary (gVisor/Kata/Firecracker or a dedicated sandbox cluster) — documented, not claimed.
- **ADR-0031 Code intelligence:** inside the knowledge engine (`nexus_knowledge.code`), Celery-indexed. Sources: Git URL
  (https only, SSRF-checked, shallow clone, no hooks), uploaded archive, or the bundled sample (`examples/banking-api`).
  Tree-sitter 0.27 for Python/JavaScript/TypeScript/Java; entities File, Module, Class, Function, Endpoint,
  DatabaseModel, Test, Dependency; edges IMPORTS, CONTAINS, CALLS, EXTENDS, IMPLEMENTS, EXPOSES, REFERENCES, TESTS,
  DEPENDS_ON, each with provenance `static` (from syntax) or `inferred` (heuristic), stored in PostgreSQL (source of
  truth); semantic code search with fastembed + Qdrant (tenant-filtered); Neo4j projection deferred to Phase 7
  (enterprise profile).
- **ADR-0032 Agentic SDLC:** agent engine orchestrates stages with an `sdlc` supervisor and agents Code Intelligence,
  Architect, Developer, QA, Security, Reviewer, Documentation. Built-in tools call the knowledge engine and sandbox
  runner with the delegation token. Two human approvals through the existing approval center: the plan
  (`request_approval` stage `plan`) and the change (PR creation through an MCP tool whose arguments contain the exact
  patch, so the approval binds the code). PR target: demo code hosting tools on `mcp-demo-server`
  (`create_pull_request`, external write, idempotent per branch; GitHub MCP is optional). A factual execution report
  (`GET /executions/{id}/report`: duration, tokens, cost, tool calls, approvals, test/scan results, audit actions) is
  computed from records, not written by a model.

Permissions (done): `repository:read` (all workspace roles), `repository:manage` and `sandbox:execute` (org admin,
developer, AI engineer); the control plane's `approval_services` default now includes `agent-engine`.

Contracts:
- Knowledge engine (`/api/v1/knowledge/repositories…`, edge already routes `/api/v1/knowledge/`):
  `POST /repositories` (JSON `{workspace_id, name, source: {type: "git", url, ref?} | {type: "sample", name:
  "banking-api"}}` or multipart archive upload) → 202 with the repository and its version (`pending → processing →
  ready | failed`); `GET /repositories?workspace_id=`, `GET|DELETE /repositories/{id}`, `POST /repositories/{id}/sync`,
  `GET /repositories/{id}/tree`, `GET /repositories/{id}/files?path=` (text ≤ 1 MiB + symbols), `GET
  /repositories/{id}/symbols?kind=&q=`, `GET /repositories/{id}/graph?level=file|symbol&focus=&depth=`, `GET
  /repositories/{id}/impact?path=|symbol_id=`, `POST /repositories/{id}/search` `{query, top_k}`, `GET
  /repositories/{id}/summary`, `GET /repositories/{id}/archive?version_id=` (tar.gz of the snapshot, for the sandbox
  runner, `repository:read`).
- Sandbox runner (`/api/v1/sandboxes…`, new edge route): `POST /sandboxes` `{workspace_id, repository_id, version_id?,
  execution_id?, ttl_seconds?}` (idempotent per execution; fetches the archive with the caller's credential; `git init`
  + base commit inside) — `sandbox:execute`; `GET /sandboxes?workspace_id=&execution_id=`, `GET /sandboxes/{id}`,
  `GET /sandboxes/{id}/tree`, `GET /sandboxes/{id}/files?path=`, `GET /sandboxes/{id}/diff`, `GET /sandboxes/{id}/runs`
  — `repository:read`; `PUT /sandboxes/{id}/files` `{path, content}`, `POST /sandboxes/{id}/patch` `{patch}`, `POST
  /sandboxes/{id}/runs` `{command: tests|security_scan|diff|commit, message?}` → run record with exit code, duration,
  truncated output, and parsed results (pytest JUnit → cases; Bandit JSON → findings), `DELETE /sandboxes/{id}` —
  `sandbox:execute`.
- Sample repository `examples/banking-api` (Django 5.2 LTS, DRF, pytest-django, SQLite, synthetic data): accounts,
  transactions with a daily limit; DEMO-001 asks agents to add a secure "update daily transaction limit" endpoint.
  `requirements.txt` pins Django==5.2.20, djangorestframework==3.18.3, pytest==9.2.0, pytest-django==4.14.0,
  bandit==1.9.4 (the sandbox image installs exactly these).

Work split: knowledge engine code intelligence (subagent), sandbox runner + image + proxy (subagent), sample repository
(subagent), agent engine SDLC + demo code hosting + integration + Compose/CI (main thread), dashboard (subagent, after
the APIs).

Progress (2026-12-06):
- [x] Foundations: Tree-sitter deps and `services/sandbox-runner` member locked; every Dockerfile copies the new
      manifest; permissions `repository:read|manage`, `sandbox:execute`; `approval_services` includes `agent-engine`
      (control plane 216 tests).
- [x] Demo code hosting on `mcp-demo-server`: `create_pull_request` (external write, one PR per branch),
      `list_pull_requests`, `get_pull_request` (demo 4 tests; hub tests updated to 10 demo tools).
- [x] Agent engine: execution `context.repository_id` (migration 0003, inherited by children, checked at submit),
      `CodeClient`/`SandboxClient`, 13 tools in `code_tools.py` (repo_summary, repo_tree, read_file, search_code,
      code_impact, sandbox_read_file/write_file/apply_patch/run_tests/security_scan/diff/commit, request_approval
      through the approval center with the same wait/resume path), SDLC agent set (`POST /defaults?set=sdlc`, the lead
      gets `desk/create_pull_request` when enabled), `GET /executions/{id}/report`; `test_sdlc.py` proves the full
      flow incl. a worker crash right after the PR (still exactly one PR) and a rejected PR (none); 55 tests (87%).
- [x] Sample repository `examples/banking-api` (subagent): Django 5.2.20 + DRF, ownership via `X-Customer-Id`, daily
      limit rule with row locks, audit model, `seed_demo`, requirement doc `docs/requirements/daily-limit-update.md`;
      51 tests, Bandit clean; `examples/banking-api/ruff.toml` declares its first-party packages. Bandit note: use
      `-x ./tests/*,*/tests/*` to exclude nested test folders.
- [~] Sandbox runner and knowledge engine code intelligence (subagents): both stopped on an API rate limit and were
      resumed with SendMessage; their partial code was scanned (labels/isolation as briefed, no unexpected hosts).
- [x] Integration groundwork: Compose `sandbox-image` (build-only), `docker-proxy` (tecnativa/docker-socket-proxy:3.4,
      CONTAINERS/EXEC/IMAGES/POST only, internal `sandbox-control` network), `sandbox-migrate`, `sandbox-runner` (8308);
      `.env.example`, provisioning `nexus_sandbox`, control plane token, agent engine `NEXUS_AGENTS_SANDBOX_URL`, edge
      `/api/v1/sandboxes`, Makefile, CI (tests with real Docker, images sandbox-runner and sandbox-python), Dependabot,
      pre-commit; integrations e2e spec updated to 10 demo tools.
- [x] ADR-0032 (Agentic SDLC). ADR-0030/0031 after the subagents report.
- [x] Sandbox runner (subagent): 111 tests (93%) on real Docker incl. the real sample (51 passed, 0 Bandit findings);
      exec-based helper (archive API cannot write to tmpfs under a read-only root); proxy pinned to v0.5.0 with
      CONTAINERS/EXEC/POST/PING only; command timeout 540 s (proxy inactivity limit).
- [x] Knowledge engine code intelligence (subagent): 134 tests + 2 opt-in (92%); summary edge counts are split by
      provenance (`{static, inferred}`); worker memory 1536m and clone limit 200 MiB; edge route for 50 MiB uploads.
- [x] Agent engine: full diff through `GET /sandboxes/{id}/diff` (run stdout is truncated), sandbox creation waits on
      `409 sandbox_creating`; 56 tests.
- [x] Dashboard (subagent): repositories (Monaco bundled locally, React Flow graph), SDLC workspace, run dialog with
      repository; 169 Vitest tests; fixes found live: summary edge counts and stale repository list in the run dialog.
      Playwright: 6 specs pass including `repositories`. README screenshots 21–23.
- [x] ADRs 0030–0032; ARCHITECTURE, data model, API conventions, identity and access, event catalog, README,
      CHANGELOG, ROADMAP verification.
- [!] Live DEMO-001 with a real model: two attempts failed on memory (20 GB model + 12 GB Docker VM + Unity 7.7 GB >
      32 GB; swap full, provider timeouts at 60 s, circuit opened). The user chose to defer it. Retry when memory allows
      (close other apps, model at 16K context, provider `timeout_seconds` 300) with
      `/private/.../scratchpad/demo001.py`-style setup: users lead + reviewer, LM Studio provider with tools, policy KB,
      sample repository, demo PR tool enabled, `set=sdlc`.
- [x] PR #8 merged as `a611766`. CI fixes during review: `dompurify` override to 3.5.1 (CVE-2026-144292 via
      monaco-editor 0.58.0; Trivy HIGH), reaper test waited for the killed container to stop (race seen in CI).
- [x] Trivy failures on `main` (2026-12-29, branch `fix/ci-trivy-scans`): CI rebuilds runtime layers, Helm development
      infrastructure hardened, workflow bridge on Spring Boot 4.1.4 and Flowable 8.0.0. Verified: 31 REST calls match the
      old bridge (only the job fields `endUserId` and `state` were added), processes started on 7.2 finish on 8.0, the
      image scan is clean. Not verified: the Helm chart on a real cluster, and the full Compose stack.

## Phase 5 — MCP integration hub and approvals (Done, 2026-12-06)

Design (to be recorded in ADRs 0026–0029):

### Ownership
- `services/mcp-hub` (package `nexus_hub`, database `nexus_integrations`): MCP server registrations (workspace-scoped),
  encrypted integration credentials (AES-256-GCM, `NEXUS_HUB_ENCRYPTION_KEY`), discovered tools (schema, schema hash,
  suggested and effective risk category, enabled), tool policies, invocation records, audit outbox. It is the policy
  enforcement point for every MCP tool call (MCP-003, MCP-006, MCP-007).
- `services/mcp-demo-server` (package `nexus_mcp_demo`): credential-free "service desk" MCP server (MCP-005), served over
  Streamable HTTP in Compose and launchable over stdio by the hub (operator allowlist).
- Control plane: approval center (ApprovalRequest + append-only ApprovalDecision), service accounts, invitation links,
  new permissions.

### Permissions (control plane catalog)
| Permission | Scope | Roles |
|---|---|---|
| `integration:read` | workspace | org_admin, developer, ai_engineer, operator, security_reviewer, auditor, viewer |
| `integration:manage` | workspace | org_admin, ai_engineer |
| `tool:execute_read` | workspace | org_admin, developer, ai_engineer, operator |
| `tool:execute_write` | workspace | org_admin, developer, ai_engineer, operator |
| `approval:read` | workspace | org_admin, developer, ai_engineer, operator, security_reviewer, auditor |
| `approval:approve` | workspace | org_admin, security_reviewer |
| `service_account:read` | organization | org_admin, security_reviewer, auditor |
| `service_account:manage` | organization | org_admin |
Invitations use `member:manage`. Approval decisions are human-only: a session-authenticated user (not an API key, a
service account, or a delegation).

### Risk categories and policy (hub)
- Categories: `read_only`, `internal_write`, `external_write`, `privileged`, `destructive`.
- Discovered tools start **disabled** with a suggested category from MCP annotations (untrusted hints, conservative:
  destructiveHint → destructive, openWorldHint → external_write, readOnlyHint → read_only, else internal_write). An
  administrator (`integration:manage`) enables a tool and confirms its category.
- Permission: read_only → `tool:execute_read`; everything else → `tool:execute_write`.
- Approval: external_write, privileged, destructive always; internal_write when the tool policy says so; read_only never.
- Re-discovery that changes a tool's description or schema disables it until reviewed again (rug-pull protection).
- Arguments validated against the tool's JSON Schema (Draft 2020-12); output truncated to the tool limit
  (default 16 KiB text); per-call deadline (default 30 s, max 120 s); stdio only from the operator allowlist
  (`NEXUS_HUB_STDIO_SERVERS`), never tenant-supplied commands; HTTP URLs checked with the gateway's SSRF rules.

### Action hash
`sha256(canonical_json({"organization_id", "workspace_id", "server": key, "tool": name, "arguments": validated args}))`
with sorted keys, no whitespace, UTF-8. Any argument change → different hash → new approval.

### Approval flow
1. Caller (agent via delegation token, or a person) → hub `POST /api/v1/integrations/tools/invoke`
   `{workspace_id, tool: "<server_key>/<tool_name>", arguments, approval_id?, context: {execution_id, call_key,
   agent_key, evidence}}`.
2. Hub authorizes via control plane, validates, computes the hash. If approval is needed and no `approval_id`: hub calls
   control plane `POST /internal/v1/approvals` (service token, caller credential in body, idempotency key
   `<execution_id>:<call_key>:<hash>` or caller-provided) and answers `409 approval_required` with
   `{approval_id, action_hash, status, expires_at}`.
3. Agent engine: tool invocation `waiting_approval` with the approval ID; execution → `WAITING_FOR_APPROVAL`; the run
   stops (worker released). The sweeper polls `GET /internal/v1/approvals/{id}` for waiting executions and re-enqueues
   them once decided; on resume the same tool call is sent again with `approval_id`.
4. Hub with `approval_id` → control plane `POST /internal/v1/approvals/{id}/consume` `{action_hash, token}`: atomic
   (row lock): approved, not expired, not consumed, same hash, same organization/workspace and requester → consumed.
   Then the tool runs. Errors: `409 approval_pending | approval_rejected | approval_changes_requested |
   approval_expired | approval_cancelled | approval_already_used | approval_mismatch` (decision comment included).
5. Rejected / changes requested / expired: the tool result tells the model (with the approver's comment); a changed call
   needs a new approval. Cancelling an execution cancels its pending approvals.
- Separation of duties: on by default; the requester cannot decide their own request.
- Immutability: decisions append-only (PostgreSQL trigger blocks UPDATE/DELETE); request payload columns immutable and
  status transitions checked by a trigger.
- Expiry: default 24 h (max 7 days); lazy on read plus `expire_approvals` management command.

### Service accounts (IAM-015)
ServiceAccount (organization, name, description, disabled_at); role assignments and API keys owned by a user OR a service
account (exactly one). Service-account keys authenticate as `principal_type: "service_account"`; `user_id` in the
internal principal is the service account ID. They cannot approve. Delegations work for their keys.

### Invitations (IAM-016)
Invitation (organization, email, role assignments, keyed token hash, expiry 7 days, accepted/revoked). Creating one
returns the same response whether or not the email is registered; the link token is shown once. Accepting requires a
signed-in user with the same email; `invite_only` registration accepts a valid invitation token.

### Agent engine
- Agent config `mcp_tools: ["<server_key>/<tool_name>", …]`, validated against the hub catalog when a version is created;
  offered to the model as `mcp__<server>__<tool>` with descriptions marked as untrusted and truncated.
- New permissions in delegation scopes: `tool:execute_read`/`tool:execute_write` per the tools' categories.
- `WAITING_FOR_APPROVAL` state (already in the lifecycle table), sweeper polling, approval link on the execution page.

### Progress (2026-12-06)
- [x] Control plane (subagent): `nexus_control.approvals` (internal + public APIs, triggers, `expire_approvals`),
      service accounts (iam), invitations (tenancy), permissions; 216 tests (95%). Deviations: problem member
      `approval_status`; delegation tokens get 401 on public decision endpoints; consume checks identity, permission,
      status, then hash; approved-but-expired → `approval_expired`. `nexus_service.AuthContext` gained
      `subject_type` (service accounts audited as `service_account`).
- [x] `services/mcp-demo-server` (`nexus_mcp_demo`): SQLite store partitioned by workspace (header
      `X-NexusAI-Workspace-Id` over HTTP, `NEXUS_MCP_DEMO_PARTITION` over stdio), 7 tools across risk categories, a
      resource and a prompt, DNS-rebinding protection; 3 tests (90%).
- [x] `services/mcp-hub` (`nexus_hub`, DB `nexus_integrations`, migration 0001): registry, encrypted credentials, SSRF
      guard (copy of the gateway's rules), stdio allowlist, discovery with rug-pull protection, tool review, catalog,
      policy-enforcing invoke with approvals via the control plane, invocation records, audit outbox, health checks
      (`list_tools`; MCP `ping` is gone in protocol 2026-07-28); 13 tests (88%) incl. real stdio and Streamable HTTP.
- [x] Agent engine: `mcp_tools` in agent config (checked against the hub catalog), MCP tools offered as
      `mcp__<server>__<tool>` with untrusted-description notes, `_call_mcp` with `WAITING_FOR_APPROVAL`, approval poller
      (5 s), wait time credited to deadlines, `PAUSED`/`resume_required` when the delegation expired, cancel withdraws
      approvals, migration 0002; 51 tests (87%).
- [x] Compose (`hub-migrate`, `mcp-hub` 8306, `mcp-demo-server` 8307), `.env.example`, provisioning, edge route
      `/api/v1/integrations/`, Dockerfiles, Makefile (`dev-hub`), CI steps and image matrix, OpenAPI `mcp-hub.json`.
- [ ] Dashboard (integrations, tools review, approval center, service accounts, invitations, waiting state).
- [x] ADRs 0026–0029; ARCHITECTURE, data model, API conventions, identity and access, event catalog.
- [x] Live (Compose, through the edge): demo server over Streamable HTTP, read-only call, external write blocked,
      requester cannot approve (SoD), approver approves, modified args → mismatch, approved call once, replay →
      `approval_already_used`, audit events delivered (`/private/.../hub_live.py` flow).
- [x] Dashboard (subagent): Integrations, tool review, try tool, invocation history, Approval center, Service accounts,
      invitations (+ public accept page), MCP tools in the agent form, waiting-for-approval states; 117 Vitest tests;
      Playwright `integrations.spec.ts` passes live.
- [x] Agent engine clears the previous pause/failure code when an execution runs again (dashboard finding).
- [x] Live with LM Studio: Support agent → search (read-only) → notify waits for approval → security reviewer approves →
      resumed (attempt 2) → sent once → COMPLETED; README screenshots 18–20 (`capture(…, { live: true })` for pages
      with an open SSE stream).
- [x] README, CHANGELOG, ROADMAP verification.
- [x] PR #7: CI green except the known dependency-review 403 (a Trivy secret-scan false positive on the literal
      service-account actor pair was fixed with a constant); merged as `dbe30a7`.

### Dashboard
Integrations (servers, credential write-only, discovery, health, tools with risk/enable/approval policy), Approval center
(queue, detail with exact arguments and hash, decision history, approve/reject/request changes, SoD hint), Service
accounts (roles, keys), Invitations (create link, list, revoke; accept page), execution page waiting-for-approval state.

## Phase 4 — Agent engine (Done, 2026-12-06)

Decisions are recorded in ADRs 0022 (data ownership, delegation tokens), 0023 (execution engine), 0024 (skills), and
0025 (memory). Verification evidence: ROADMAP.md, Phase 4.

### A. Control plane
- [x] Permissions `agent:read|configure|execute`, `memory:read|manage` and role mapping
- [x] Delegation tokens: `POST /internal/v1/delegations` (agent-engine only, scopes ⊆ caller, TTL cap, no re-delegation,
      audited); `/internal/v1/authorize` accepts them (scopes ∩ current permissions, bound workspace, session/API key
      re-validated); tests in `tests/test_internal.py::TestDelegation`

### B. Agent engine (`services/agent-engine`, package `nexus_agents`, database `nexus_agents`)
- [x] Models and migration 0001 (LangGraph checkpoint tables created by `nexus-agents migrate`)
- [x] Agent registry with immutable versions, default Supervisor and Research agents, effective tools
- [x] Skills: parser/validator, versions, catalog (`skills/`), skills cannot grant tools
- [x] Executions: idempotent submission, delegation, LangGraph graph with checkpoints, lifecycle, limits, budgets,
      cancel/pause/resume/retry, heartbeats, stale takeover, sweeper, output schema
- [x] Tools: `knowledge_search`, `delegate_to_agent` (parallel, inline child runs), `recall_memory`, `propose_memory`,
      `create_report`; per-call authorization; side effects keyed by invocation ID
- [x] Memory: proposals, approval, personal-data guard (Luhn for cards, grouped phone numbers), FTS recall, export,
      expiry purge
- [x] SSE timeline with commit-safe `(tx_id, id)` cursors
- [x] Tests: 44, coverage 88% (`tests/test_executions.py`, `test_registry.py`, `test_memory.py`, `test_units.py`,
      `test_clients.py`)

### C. Platform
- [x] Dockerfile (skills copied to `/opt/nexus/skills`), Compose `agent-migrate`, `agent-engine` (8304), `agent-worker`
- [x] Provisioning of `nexus_agents`, `.env.example` keys, control plane service token, edge route (no buffering)
- [x] Makefile (tests, typecheck, OpenAPI, Bandit, `dev-agents`, `dev-agents-worker`), CI steps and image matrix,
      pre-commit, Dependabot
- [x] OpenAPI `docs/api/openapi/agent-engine.json`

### D. Dashboard
- [x] Agents, agent detail and versions, run dialog with `Idempotency-Key`
- [x] Executions list and detail with live SSE timeline (`fetch` streaming, opaque `Last-Event-ID`) and controls
- [x] Skills (catalog, validation, versions from the stored SKILL.md), Memory (review, search, add, delete, export)
- [x] Vitest (96 total), Playwright `e2e/agents.spec.ts`, README screenshots 14–17 (`NEXUS_SCREENSHOT_ONLY` refreshes
      selected screenshots)

### E. Documentation and verification
- [x] ADRs 0022–0025, ADR-0003 status, ARCHITECTURE, data model, API conventions, identity and access, event catalog,
      README, CHANGELOG, ROADMAP verification
- [x] Live run with LM Studio (Supervisor → 2 × Research → report) and worker `SIGKILL` → resumed without repeating
      `create_report`
- [x] GitHub Actions on PR #6: all jobs green except the known dependency-review 403; merged as `8ccc6b7`

## Phase 3 — Knowledge engine (Done, 2026-12-06)

Design decisions: ADR-0018 (service, ingestion pipeline, Celery/RabbitMQ, SeaweedFS object storage), ADR-0019
(Qdrant, mandatory tenant filters), ADR-0020 (local embeddings: sentence-transformers models on ONNX Runtime, MiniLM
default, measured threshold 0.35), ADR-0021 (grounded answers, citation validation, insufficient evidence).

### A. Shared code
- [x] `packages/nexus-service`: request context, middleware, problem details, control-plane authorizer, audit outbox
      (model-agnostic, sync or async sessions, system actor), PATCH base classes; the gateway moved onto it (72 tests pass)
- [x] `nexus_testing.service_auth.FakeAuthorizer` shared by service test suites

### B. Knowledge engine (`services/knowledge-engine`, package `nexus_knowledge`)
- [x] Config, UTC database engines (async API, sync worker), models, migration `0001` (upgrade/downgrade/check verified)
- [x] Extraction with content-based type detection and unsafe-input rejection (PDF, DOCX, Markdown, text, HTML, CSV)
- [x] Chunking: fixed, recursive, token (model tokenizer), Markdown heading; exact offsets, sections, pages
- [x] Embeddings: fastembed (MiniLM default, baked into the image) and the labeled deterministic test embedder
- [x] Qdrant index with mandatory `TenantScope`; PostgreSQL re-check of every hit
- [x] Ingestion pipeline: idempotent claim, deterministic chunk IDs, transient vs permanent failures, retries,
      versions, deduplication (advisory lock), purge jobs, stale-job sweeper
- [x] Celery on RabbitMQ: acks late, reject on worker loss, prefetch 1, dead-letter queue
- [x] Object storage: S3 (SeaweedFS) and filesystem stores
- [x] API: knowledge bases, documents, versions, retry, chunks, query (generative via the LLM gateway, extractive)
- [x] Tests on real PostgreSQL and Qdrant (+ SeaweedFS for S3): 54 tests incl. cross-tenant isolation and the real
      embedding model; coverage 83%
- [x] Control plane: `knowledge:read|manage|query` permissions and role mapping (127 tests pass)

### C. Platform
- [x] Image (`services/knowledge-engine/Dockerfile`, ~930 MB, model included, offline at runtime)
- [x] Compose: rabbitmq, qdrant (API key, telemetry off), object-store (SeaweedFS, generated identity, telemetry off),
      knowledge-migrate, knowledge-engine, knowledge-worker; provisioning, `.env.example`, edge route (25 MiB uploads)
- [x] CI (Qdrant service, coverage gate, model cache, image scan), Makefile (`dev-knowledge`, `dev-knowledge-worker`),
      pre-commit, Dependabot
- [x] Dashboard (fork): Knowledge page, create/edit, detail with uploads and progress, document sheet (versions, retry,
      chunks), Ask panel with citations; 68 Vitest tests; Playwright `knowledge.spec.ts`; screenshot spec extended
- [x] Compose end-to-end: API smoke test through the edge (ingestion 1.0 s, cited answer, insufficient evidence, dedup,
      audit); Playwright `onboarding`, `llm-gateway`, `knowledge` pass locally and in CI (PR #5, all 9 jobs green)
- [x] Generative answers from LM Studio (Qwen 3.6 35B-A3B): cited answer; model-declared insufficient evidence
- [x] Worker healthcheck (`celery inspect ping`): `docker compose up --wait` rejects services without one
- [x] ADRs 0018–0021, ARCHITECTURE, API conventions, data model, identity and access updated
- [x] README (status, features, screenshots 12–13, diagram, ports), CHANGELOG, ROADMAP verification (all four criteria met)

## Later phases

See [ROADMAP.md](ROADMAP.md) for scope and acceptance criteria of Phases 2–11. Deferred items noted during
Phase 1: service accounts and invitations (P5), feature flags (P8), PostgreSQL row-level security
evaluation (P11), audit export to write-once storage (P11).

## Known issues and notes

- CI's backend lint job also runs Bandit (`make security` locally; `make lint` does not include it). Run it before
  pushing: asserts in production code (B101) fail the job.

- Docker memory (2026-12-06): `agentops` + `finflow` (about 6.5 GB) plus the NexusAI core stack overloaded the 7.9 GB
  Docker VM (host load average above 150). At the user's request the VM was raised to 12 GB, and build cache (28 GB),
  dangling images, and anonymous dangling volumes were pruned; other projects' images, containers, and named volumes
  were left alone.
- SeaweedFS server mode takes `-master.telemetry=false` (plain `-telemetry=false` makes it print usage and exit).

- `Security / Dependency review` fails with HTTP 403 on every pull request: the dependency review API needs a
  public repository or GitHub Advanced Security, and the repository is private. Restricting the job to public
  repositories was proposed but needs the user's approval (it disables a security check); alternatives are
  making the repository public or enabling GitHub Advanced Security.

- Security fix during Phase 1 self-review: API keys could remove their owner from an organization through the
  self-removal path; now blocked (regression test in `test_api_keys.py`).
- Local Trivy runs flag the development JWT key in `apps/control-plane/.nexus/keys/` (gitignored, generated
  by tests); exclude that directory locally. CI checkouts do not contain it.

- Docker Desktop VM is 12 GB (since Phase 3). With `agentops` and `finflow` running, the NexusAI core stack plus the
  agent engine fit (about 6.5 GB used in total); loading a 20 GB LM Studio model on top pushes the host to ~14 GB swap.
- LM Studio on this machine serves on port 1235 (not the default 1234); its 35B models need ~20 GB and push the host
  into swap while loaded. Unload models and stop the server after verification (`lms unload --all`,
  `lms server stop`).
- `docker compose build llm-gateway` builds nothing: the gateway image is built by the `llm-gateway-migrate`
  service (`docker compose build llm-gateway-migrate`, or `make up`).
- React Router logs "No HydrateFallback element provided" when a lazy route is opened directly (Phase 1 behavior).
- Every Playwright run registers a new `e2e-<timestamp>@example.com` user and organization in the local
  database (and the screenshot spec creates synthetic "Acme Robotics" data). `docker compose down -v` resets it.
- The registration throttle is 5/hour per IP by default; `.env.example` sets 60/hour for local development
  because host traffic reaches the API from a single Docker gateway address.
- Unauthenticated page loads log one expected `401` from the session-restore refresh call in the browser
  console (HttpOnly refresh-cookie design).
- Deferred to later phases: service accounts and invitations (P5), feature flags (P8), docs link checking and
  Helm validation in CI (P11), PostgreSQL row-level security evaluation (P11), audit export to WORM storage (P11).
- `development.txt` and `rules.txt` (the original brief and rules) are kept unchanged at the repository root.
- OpenAPI documents of the FastAPI services (gateway, knowledge, agent engine) list FastAPI's default `422
  HTTPValidationError` for every operation, but the services return `400` problem details for validation errors.
  Fix centrally in `nexus_service` (override the generated responses) — candidate for Phase 11 API polish.
- Agent engine: after a worker crash, takeover waits for `stale_execution_seconds` (120) plus up to one sweep (30 s).
  The SSE stream polls PostgreSQL every 0.5 s per open stream, and its snapshot horizon is cluster-wide, so a long
  write transaction in another database on the same server delays (never loses) timeline events. Execution answers
  are shown as plain text in the dashboard (Markdown is not rendered).
- Agent engine tests trace greenlets (`[tool.coverage.run] concurrency = ["greenlet", "thread"]`); without it, lines
  after `await` inside SQLAlchemy calls are reported as uncovered.
- Changing an unreleased initial migration requires recreating the local database: `docker compose stop agent-engine
  agent-worker`, `DROP DATABASE nexus_agents WITH (FORCE)`, `docker compose up -d --wait`.
