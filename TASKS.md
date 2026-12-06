# TASKS

Status legend: `[x]` done and verified · `[~]` in progress · `[ ]` not started · `[!]` blocked (see notes)

**Current phase:** Phase 4 — Agent engine: **implemented and verified locally**; pull request from
`feat/phase-4-agent-engine` pending CI and merge. Next: Phase 5 (MCP hub and approvals). The user asked to complete
Phases 4–11 one after another.
**Repository:** https://github.com/CagilDisbudak/nexus-ai-platform (private).
**Last updated:** 2026-12-06

## Next steps

1. Open the Phase 4 pull request, wait for CI (the new `Agent engine tests` step and the `agent-engine` image build run
   there for the first time), fix failures, merge.
2. Phase 5 (MCP integration hub and approvals): read ROADMAP Phase 5, REQUIREMENTS MCP-*/APR-*, ADR-0014/0022/0023.
   Plan: `services/mcp-hub` + demo MCP server, tool registry and policies, approval requests in the control plane,
   `WAITING_FOR_APPROVAL` in the agent engine (state already in the lifecycle table), MCP tools offered to agents
   through the same per-call authorization as built-in tools.
3. Pending user decision: `Security / Dependency review` — the auto-mode classifier blocks editing the workflow; the user
   can edit `.github/workflows/security.yml` (add `&& !github.event.repository.private` to the job condition), allow it,
   or make the repository public. Dependabot PRs #1/#3/#4 were closed (2026-12-06); Django major/minor updates ignored.

---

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

## Phase 4 — Agent engine (Implemented 2026-12-06; PR and CI pending)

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
- [ ] GitHub Actions on the Phase 4 pull request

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
