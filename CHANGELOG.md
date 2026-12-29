# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project will adhere to
[Semantic Versioning](https://semver.org/) once it publishes releases.

## [Unreleased]

### Added — Phase 0 (architecture and planning)
- Requirements baseline with numbered, verifiable requirements (`REQUIREMENTS.md`).
- Architecture document with logical planes, deployment units, data ownership, technology responsibility
  matrix, consistency model, and port plan (`ARCHITECTURE.md`).
- Roadmap with acceptance criteria for Phases 0–11 (`ROADMAP.md`) and task tracking (`TASKS.md`).
- ADRs 0001–0013, data model with ER diagrams, domain event envelope and catalog, API conventions, identity
  and access design, security policy.
- Agent instructions (`AGENTS.md`, `CLAUDE.md`).

### Added — Phase 1 (foundation)
- uv workspace for Python services and packages; shared pytest plugin that provides real PostgreSQL through
  Testcontainers (with Docker Desktop socket detection).
- Django 5.2 LTS control plane:
  - Validated configuration with production safety checks, structured JSON logging, correlation IDs,
    RFC 9457 problem details, request size limits, security headers, health and readiness probes.
  - Authentication: registration, login (Argon2id, timing-equalized failures), RS256 access tokens bound to
    server-side sessions, rotating refresh tokens with reuse detection and leeway, logout, session
    management, password change with revocation of other sessions, JWKS endpoint, rate limiting, Origin
    checks for cookie endpoints.
  - Tenancy: organizations with default workspaces, memberships, workspaces with data classification.
  - Scoped RBAC: permission catalog and eight system roles synchronized from code, organization- and
    workspace-scoped role assignments, escalation prevention, last-administrator protection with row locks,
    platform administrators without implicit tenant access.
  - Personal API keys: keyed-hash storage, scope intersection with the owner's permissions, organization and
    optional workspace binding, expiry, revocation.
  - Append-only audit trail: ORM guard, PostgreSQL trigger, keyed integrity hashes, redaction, retention purge,
    integrity verification command, filtered cursor-paginated API.
  - OpenAPI 3 schema generated from code (`docs/api/openapi/control-plane.yaml`).
- Test suite on real PostgreSQL 18 covering authentication, authorization, cross-tenant isolation,
  concurrency, audit immutability and integrity, API keys, configuration, and OpenAPI validity.
- Container images (non-root, read-only root filesystem in Compose), Docker Compose core environment with
  an NGINX edge, idempotent per-service database provisioning, Makefile, environment bootstrap script.
- Dashboard (React 19, TypeScript 6, Vite 8, Tailwind 4, shadcn/ui-style Radix components, TanStack Query,
  Zustand, React Router 8): sign-in and registration, onboarding, organization and workspace switching,
  overview built from live data (organization summary, permissions, recent audit events, service health,
  getting-started checklist), workspaces, team members and role assignments, roles and permission matrix,
  API keys (token shown once), audit log with filters and cursor pagination, profile, sessions, and password
  change; dark and light themes. Access tokens stay in memory with single-flight refresh.
- Vitest component tests and a Playwright end-to-end test (register → create organization → open workspace
  → members → sign out) that passes against the Compose edge; a gated Playwright spec regenerates the README
  screenshots from the running application.
- Edge image (`infrastructure/docker/edge/Dockerfile`) on mainline NGINX 1.31.7.
- GitHub Actions workflows for linting, type checking, tests with coverage gate, image builds with Trivy
  scans, end-to-end tests, dependency review, and filesystem scanning (actions pinned to commit SHAs);
  Dependabot configuration; pre-commit hooks.

### Added — Phase 11 (production hardening and release)
- Helm chart `deploy/helm/nexusai` for the core services, with optional bundled evaluation infrastructure. Pods are
  hardened (non-root, read-only filesystem, seccomp, no capabilities, ServiceAccounts without tokens). The chart
  sets probes, rolling updates with a drain, migrations in an init container, HPAs, PodDisruptionBudgets, and
  default-deny network policies (ADR-0044, `docs/operations/kubernetes.md`).
- Security hardening evaluation: PostgreSQL row-level security and OIDC are recorded as follow-ups
  (`docs/security/hardening-evaluation.md`).
- Third-party license inventory for Python and dashboard dependencies (`docs/legal/`).
- Project completion report against the brief's §37 (`docs/completion-report.md`).
- A Locust scenario and load-testing method (`tests/load/`, `docs/operations/load-testing.md`). It has not been run,
  so no results are published.
- README GIFs recorded from the running application (`e2e/readme-gifs.spec.ts`, `scripts/make-readme-gifs.sh`), and
  refreshed screenshots.

### Changed — Dashboard redesign (ADR-0045)
- New application frame: an always-dark icon rail of areas, a contextual sub-navigation with the organization and
  workspace switchers, a sticky glass top bar (breadcrumbs, health, pending approvals, language, theme), a status
  line (motion switch, version, dependency latencies), and a mobile sheet with every area.
- Command palette (⌘K / Ctrl+K): every permitted page, workspace switching, theme, language, and motion.
- "Midnight & Paper" design tokens for light and dark themes, mapped onto the shadcn/ui roles; color is reserved for
  meaning (live, model work, waiting on a person, failed).
- New NexusAI mark, wordmark, favicon, and README mark.
- Redesigned overview built only from real data: greeting and state summary, command bar, live platform flow,
  KPIs, gateway traffic, system and provider health, recent executions, pending approvals, audit trail, setup or
  access. Queries the caller cannot read are not sent.
- Turkish interface (`src/lib/i18n`): English source strings, Turkish dictionary, locale-aware numbers and relative
  times, and a unit test that fails on untranslated strings. The shell and the overview are translated.
- End-to-end tests navigate through the rail and the sub-navigation (`e2e/support/navigation.ts`).
- Fixed: workflow run pages (`…/workflow-runs/:id`) now highlight the Workflows area. They had fallen back to Workspace.
- README recordings redone as four full-width stories: documents, approvals, models, and code. Each has numbered
  on-screen captions, a visible cursor with click ripples, and answers from a local model. Sign-in and model waits
  are cut from the recordings.

### Added — Phase 10 (optional AWS integration)
- Bedrock in the LLM gateway: region from provider settings, IAM role (default credential chain) or Bedrock API key,
  live `ListFoundationModels` discovery with capability mapping (ADR-0043).
- Bedrock (Titan v2) embeddings backend in the knowledge engine, refused for workspaces above a configured
  classification.
- Agent engine adapters for Bedrock Agents, AgentCore Runtime (W3C trace context passed on), and AgentCore Memory.
- Least-privilege Terraform templates (`infrastructure/terraform/aws`, never applied by NexusAI) and
  `docs/cloud/aws.md` with setup, cost, cleanup, and tested/untested status; tests without AWS credentials (Stubber).

### Added — Phase 9 (observability)
- OpenTelemetry tracing in every service (FastAPI, Django, Celery, httpx, SQLAlchemy, psycopg) with W3C propagation;
  agent executions use their UUID as trace ID across tasks; logs carry `trace_id`/`span_id` (ADR-0040).
- Redaction before export (`RedactingExporter`): sensitive keys, embedded credentials, configured keys; prompts and
  completions off by default; a second redaction pass in the collector.
- Prometheus `/metrics` on every service: HTTP by route template, model calls/tokens/cost/latency/TTFT, retrieval by
  strategy, Qdrant latency, workflow jobs, Kafka lag, and database-measured agent, tool, MCP, ingestion, approval,
  workflow, and outbox gauges; postgres-exporter, RabbitMQ and Qdrant metrics.
- `observability` Compose profile (`make up-observability`): OpenTelemetry Collector, Prometheus with SLI/SLO rules and
  alerts, Grafana with three generated dashboards (targets labeled), Jaeger, and self-hosted Langfuse 4 (ClickHouse,
  Redis, S3) receiving generations, tools, retrievals, and execution sessions; optional LangSmith exporter (ADR-0041,
  ADR-0042).
- `scripts/verify_observability.py`; ADRs 0040–0042.

### Added — Phase 8 (enterprise distributed workflows)
- Visual workflows in the control plane (`nexus_control/workflows/`, ADR-0036): 21 node types, graph validation, a
  constrained expression language (`nexus_common/expressions.py`, AST allowlist, no `eval`), definitions with optimistic
  locking (`revision`), immutable published versions, five templates, export, idempotent runs (key + input
  fingerprint), pause, resume, cancel, and permissions `workflow:read/manage/execute`.
- BPMN compilation (with diagram interchange from editor positions) and deployment to Flowable 7.2 in the new
  `services/workflow-bridge` (Spring Boot 3.5, service-token filter, own database `nexus_flowable`).
- `services/workflow-worker` (`nexus_workflows`): executes Flowable external jobs for every work node with the
  starter's delegated permissions; records job outcomes before completing them (no repeated side effects after a crash),
  waits without spending retries, retry policies with backoff and jitter (external writes never retry), error edges,
  human approvals through the approval center, an SSRF-guarded HTTP Request node behind a feature flag, saga
  compensation with honest reporting of irreversible effects (ADR-0038), and an approval sweep.
- Domain events (ADR-0037): transactional outbox in the control plane (`approval.decided` → `nexus.approvals.v1`),
  `relay_domain_events` with an idempotent Kafka producer, an aiokafka consumer in the worker with processed-event
  records, dead letters with retry history, and an authorized, audited replay/discard API
  (`/api/v1/workflow-dead-letters`).
- Feature flags (ADR-0039): organization values and workspace overrides for `workflows`, `workflow_http_requests`,
  `rag_playground`, and `evaluations`, enforced in the control plane and the knowledge engine
  (`ControlPlaneAuthorizer.feature_enabled`) and reflected in the navigation; permission `feature_flag:manage`.
- Dashboard: workflows list with templates and dead letters, the React Flow editor (node library, configuration panel,
  edge kinds, validation, save with conflict detection, publish, run), versions with a bpmn-js viewer, run pages with
  live node states, timeline, compensations, and controls, and a feature-flags settings page.
- Compose `enterprise` profile: Kafka 4.4 (KRaft), topic initialization, the domain-event relay, the workflow bridge, and
  the worker; new secrets in `.env.example`; Makefile and CI cover the worker; ADRs 0036–0039.

### Changed — Phase 8
- The control plane's internal approval read includes the decisions (comments reach workflows).
- Every Python image copies the new workspace member's `pyproject.toml`.

### Added — Phase 7 (advanced RAG and evaluation)
- Retrieval strategies behind one interface (`nexus_knowledge/retrieval/`, ADR-0033): Classic, Reranking (local
  cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2`, baked into the image), Multi-query, RAG-Fusion, Hybrid (Elasticsearch
  BM25 + Qdrant, Reciprocal Rank Fusion), Self-RAG-inspired (labeled; relevance and support reflection), Corrective RAG
  (knowledge-base only), and GraphRAG (Neo4j entity graph). Every hit is re-checked in PostgreSQL; steps, usage, and
  warnings are reported per strategy. `/query` gains `strategy` and `rerank`; `GET /strategies` reports availability.
- RAG Playground API (`POST /api/v1/knowledge/playground`) and dashboard tab: up to eight strategies side by side.
- Code-aware chunking (Tree-sitter definition boundaries; Python, JavaScript, TypeScript, Java source files accepted as
  documents with symbol sections) and parent-child chunking (children embedded, parents returned with the matched
  child).
- Enterprise indexes (ADR-0034): Elasticsearch lexical index and Neo4j graph (heuristic, model-free entity graph for
  GraphRAG; code graph projection with the CODE-003 labels and relationships, explorable in Neo4j Browser), written by
  the ingestion and code-indexing pipelines, rebuildable with `nexus-knowledge rebuild-lexical` / `rebuild-graph`;
  Compose profile `enterprise` and `make up-enterprise`.
- RAG evaluation (ADR-0035): datasets (create, import JSON/JSONL/CSV, items), the bundled benchmark
  `examples/rag-benchmark` (10 synthetic documents, 30 labeled questions, `validate.py`) with a one-click installer,
  runs executed by the knowledge worker with a delegation token (resumable, cancellable, idempotent per item and
  strategy), deterministic metrics (Precision@K, Recall@K, MRR, NDCG@K, evidence recall, citation correctness),
  optional LLM-as-a-judge metrics labeled with the judge model, per-strategy summaries, CSV/JSON exports, and
  `scripts/rag_eval.py` (`setup`, `run`, `verify`).
- Dashboard: RAG Playground, Evaluations (datasets, sample installer, import, new run, runs, run detail with summary,
  judge table, per-item results, exports), strategy selector and steps on the Ask tab, code and parent-child chunking
  options.
- Permissions `evaluation:read` and `evaluation:manage` (following the knowledge permissions); the control plane allows
  `knowledge-engine` delegations; `NEXUS_KNOWLEDGE_ENCRYPTION_KEY`, `NEXUS_ELASTIC_PASSWORD`, `NEXUS_NEO4J_PASSWORD`.
- ADRs 0033–0035.

### Fixed — Phase 7
- `code_repositories` lacked the `current_version_id`/`latest_version_id` foreign keys that migration 0002 declared with
  `use_alter`; migration 0003 creates them.
- The knowledge engine now declares its `cryptography` dependency (found when the image failed to start).

### Added — Phase 6 (code intelligence and Agentic SDLC)
- Code intelligence in the knowledge engine: repositories from the bundled sample, Git https URLs (SSRF-checked shallow
  clones without hooks), or archives; deterministic snapshots; Tree-sitter analysis of Python, JavaScript,
  TypeScript, and Java into files, symbols (modules, classes, functions, endpoints, models, tests), dependencies, and
  edges marked `static` or `inferred`; graph, impact, semantic search, summary, and archive APIs (ADR-0031).
- `services/sandbox-runner` (`nexus_sandbox`): ephemeral sandboxes from repository snapshots in hardened containers
  (uid 10001, read-only root, tmpfs, no network, no capabilities, limits, no host mounts) started through a restricted
  Docker proxy; allowlisted `tests`, `security_scan`, `diff`, and `commit` commands with parsed JUnit and Bandit
  results; path-safe file writes and patches; a label-scoped reaper (ADR-0030).
- Agentic SDLC: Code Intelligence, Architect, Developer, QA, Security, Reviewer, and Documentation agents led by an
  `sdlc` agent (`POST /defaults?set=sdlc`); 13 code, sandbox, and stage-approval tools; execution context
  (`repository_id`); plan approval through the approval center; demo code hosting tools on the demo MCP server with
  one pull request per branch; a factual execution report (ADR-0032).
- Sample repository `examples/banking-api` (Django 5.2 LTS, DRF, synthetic data, 51 tests) with the requirement for the
  DEMO-001 change.
- Dashboard: Repositories (connect, files with a locally bundled Monaco viewer, React Flow code graph, impact, search,
  summary, versions), the SDLC workspace on executions (stages, sandbox files, diff, tests, security, plan, report,
  artifacts), SDLC agent installation, and repository selection when running agents.
- Permissions `repository:read`, `repository:manage`, and `sandbox:execute`; the agent engine may request approvals.
- Compose services `sandbox-image`, `docker-proxy` (internal network), `sandbox-migrate`, and `sandbox-runner` (8308);
  edge routes for sandboxes and repository uploads; CI tests with real Docker sandboxes and image builds.
- ADRs 0030–0032; OpenAPI schema `docs/api/openapi/sandbox-runner.json`.

### Added — Phase 5 (MCP integration hub and approvals)
- `services/mcp-hub` (FastAPI, MCP Python SDK 2.3) owning `nexus_integrations`: MCP servers over Streamable HTTP or
  operator-approved stdio commands, write-only encrypted credentials, SSRF checks before every connection, tool
  discovery, review before use, and rug-pull protection (a changed tool is disabled until reviewed again) (ADR-0026).
- Tool risk categories (read-only, internal write, external write, privileged, destructive) with a policy check on
  every call: category permission, JSON Schema validation, approval, deadline, and output limit; invocations audited
  without storing outputs (ADR-0027).
- Approval center in the control plane: requests bound to the SHA-256 hash of the exact action, single use, bound to
  the requester, decided only by signed-in people with `approval:approve`, separation of duties by default,
  approve / reject / request changes / expire / cancel, and an append-only history enforced by PostgreSQL triggers
  (ADR-0028).
- Agents use MCP tools: assigned per agent version, offered with untrusted-description notes; calls that need approval
  move the execution to `WAITING_FOR_APPROVAL` without holding a worker and resume once a person decides; rejections
  and requested changes reach the model with the approver's comment.
- `services/mcp-demo-server`: a credential-free service desk MCP server with tools in every category, partitioned by
  workspace.
- Service accounts with role assignments and their own API keys, and invitation links that do not reveal whether an
  email is registered; `invite_only` registration works with invitations (ADR-0029).
- Control plane permissions `integration:read|manage`, `tool:execute_read|execute_write`, `approval:read|approve`,
  `service_account:read|manage`.
- Dashboard: Integrations (servers, tool review, try a tool, invocation history), Approval center, Service accounts,
  invitations (create, revoke, public accept page), MCP tools in the agent form, and waiting-for-approval states in
  executions.
- Compose services `hub-migrate`, `mcp-hub` (8306), and `mcp-demo-server` (8307); edge route `/api/v1/integrations/`;
  CI tests, images, and Trivy scans for both services.
- ADRs 0026–0029; OpenAPI schema `docs/api/openapi/mcp-hub.json`.

### Added — Phase 4 (agent engine)
- `services/agent-engine` (FastAPI API, Celery execution worker, migration job) owning the `nexus_agents`
  database: agents and immutable versions, skills and versions, executions, timeline events, tool invocations,
  artifacts, idempotency records, long-term memory, an audit outbox, and LangGraph checkpoints (ADR-0022).
- Delegated authorization: the control plane issues delegation tokens (`POST /internal/v1/delegations`) bound
  to the requester, one workspace, and the scopes an agent tree needs; every use re-validates the session or
  API key and intersects with current permissions. Tokens are stored encrypted per execution (ADR-0022).
- LangGraph executions (model ⇄ tools) with a PostgreSQL checkpointer and the AGT-003 lifecycle state machine:
  - Supervisor and Research default agents; parallel sub-agent delegation with depth limits;
  - built-in tools `knowledge_search`, `delegate_to_agent`, `recall_memory`, `propose_memory`, and
    `create_report`, each re-authorized on every call, with side effects keyed by the tool invocation;
  - iteration limits, deadlines, token and cost budgets on the execution tree, cancellation, pause, resume, and
    retry from the last checkpoint; optional JSON Schema output with one correction turn;
  - heartbeats, stale-run takeover, and a sweeper, so a killed worker resumes without repeating completed side
    effects (ADR-0023).
- Idempotent submission with `Idempotency-Key` (replay `200`, different payload `409`).
- Execution timeline over Server-Sent Events with opaque resumable cursors that never skip events committed
  out of order by parallel sub-agents.
- Skills: `SKILL.md` packages with YAML frontmatter, validation, warnings for permission-changing wording and
  scripts (never executed), immutable semver versions, a bundled catalog (`skills/`), and a hard rule that
  skills cannot grant tools (ADR-0024).
- Long-term memory that agents can only propose; people approve, reject, add, search, delete, and export it;
  personal data is refused; expired memory is purged (ADR-0025).
- Control plane permissions `agent:read`, `agent:configure`, `agent:execute`, `memory:read`, and
  `memory:manage`, mapped to the system roles.
- Dashboard: Agents (create, versions, default agents, run), Executions (list, detail with sub-agents, tool
  calls, artifacts, usage, controls, and a live timeline read with `fetch` streaming), Skills (catalog,
  validation, versions), and Memory (review queue, search, add, delete, export).
- Compose services `agent-migrate`, `agent-engine` (port 8304), and `agent-worker`; edge route
  `/api/v1/agents` without response buffering; CI coverage gate, image build, and Trivy scan for the agent
  engine.
- ADRs 0022–0025; OpenAPI schema `docs/api/openapi/agent-engine.json`.

### Added — Phase 3 (knowledge engine)
- `services/knowledge-engine` (FastAPI API, Celery worker, migration job) owning the `nexus_knowledge` database:
  knowledge bases, documents, versions, chunks, and an audit outbox (ADR-0018).
- Uploads up to 20 MiB of PDF, DOCX, Markdown, text, HTML, and CSV. The type is detected from the content, and
  macro-enabled or oversized DOCX packages, encrypted PDFs, and PDFs without text are rejected.
- Chunking strategies: fixed-size, recursive character, token-based (embedding model tokenizer), and Markdown
  heading. Every chunk keeps exact offsets, its page, and its section path.
- Local embeddings with `sentence-transformers/all-MiniLM-L6-v2` on ONNX Runtime (fastembed), baked into the image,
  with a measured default similarity threshold (ADR-0020). A labeled deterministic embedder serves tests.
- Qdrant collections per embedding model with mandatory tenant filters, and a PostgreSQL re-check of every hit
  (ADR-0019).
- Ingestion on RabbitMQ through Celery:
  - idempotent jobs, retries with backoff for transient failures, stable error codes for permanent ones;
  - manual retry, progress stages, a dead-letter queue, and a sweeper for lost jobs.
- Content hashing and deduplication, document versions (only the current version is cited), soft deletion with
  background purge of vectors and stored files.
- Questions answered with citations (document, version, chunk, section, page, passage) in two modes:
  - generative, through the LLM gateway with the caller's permissions and budgets;
  - extractive, quoted passages with no model.

  Invented citation markers are removed and reported. Questions without evidence get an explicit
  insufficient-evidence response (ADR-0021).
- S3-compatible object storage: SeaweedFS in Compose (authenticated, telemetry off), with any S3 service
  configurable instead.
- Control plane permissions `knowledge:read`, `knowledge:manage`, and `knowledge:query`.
- Dashboard:
  - Knowledge page with knowledge bases and their chunking and embedding settings.
  - Knowledge base detail with drag-and-drop uploads, live ingestion progress, versions, retries, and a chunk viewer.
  - Ask panel with clickable citations and an insufficient-evidence state.
- Shared `packages/nexus-service` (request context, problem details, control-plane authorization, audit outbox,
  PATCH rules) used by the gateway and the knowledge engine.
- ADRs 0018–0021; OpenAPI schema `docs/api/openapi/knowledge-engine.json`.

### Added — Phase 2 (LLM gateway)
- `services/llm-gateway`: FastAPI service with SQLAlchemy 2.1 (async, psycopg 3) and Alembic migrations
  shipped in the package, owning the `nexus_gateway` database. It uses the LiteLLM 1.112.2 SDK; the LiteLLM
  Proxy is not deployed. The bundled cost map and offline token counting mean nothing is downloaded at
  import (ADR-0015).
- Providers: deterministic (in-process, labeled `simulated`, with fault injection), LM Studio, Ollama,
  OpenAI-compatible, OpenAI, Anthropic, Gemini, and Bedrock. The cloud kinds are configured but not
  live-verified. Model discovery, capability detection, and connection tests are included.
- Routing by model alias with fallbacks, or by strategy: priority, lowest latency, lowest cost, or highest
  quality, with `local_only` and `approved_only` constraints. Data classification is enforced before
  routing and before every fallback; an explicitly requested model that is not permitted returns
  `403 data_classification_violation`.
- Resilience:
  - Retries with exponential backoff and full jitter that honor `Retry-After`.
  - Per-provider circuit breakers with half-open recovery.
  - Per-model RPM limits and latency tracking.
  - Fallback only before the first streamed event.
- Chat completions as JSON or SSE streams (`nexus.route`, OpenAI-style chunks, `nexus.reasoning`,
  `nexus.usage`, `[DONE]`), with structured output and tool definitions passed to capable models.
- Reasoning control: `reasoning_effort` on requests, with a per-model default. Reasoning tokens are
  reported, and a warning is returned when hidden reasoning uses up `max_tokens`. Reasoning text is never
  returned.
- Budgets per organization or user (daily, monthly, total), reserved under `SELECT … FOR UPDATE`, then
  settled or released, with a sweeper for stale reservations (ADR-0017).
- Usage records with tokens, cost, cost basis (`provider_price` or `operational_estimate`), latency, and
  time to first token, plus a usage summary API and a model health API.
- Control plane:
  - Permissions `model:read`, `model:configure`, `model:invoke`, and `usage:read`.
  - Internal API authenticated with service tokens: `POST /internal/v1/authorize` and the idempotent
    `POST /internal/v1/audit-events`.
  - Gateway audit events delivered through a transactional outbox (ADR-0014).
- Shared `packages/nexus-common` (UUIDv7, structured logging, redaction).
- Compose:
  - Gateway service and migration job.
  - Gateway database provisioning.
  - Host access to LM Studio and Ollama through `host.docker.internal`.
  - Edge routes for the gateway APIs with unbuffered SSE.
- CI: lint, type checks, tests with a coverage gate, OpenAPI drift, and an image scan for the gateway.
- OpenAPI schema for the gateway (`docs/api/openapi/llm-gateway.json`). ADRs 0014–0017.
- Gateway API conventions:
  - In PATCH bodies, `null` clears fields that may be empty (for example a model's RPM limit or a
    provider's custom endpoint) and is rejected with `400` for every other field.
  - Usage listings accept `?days=`.
  - Daily usage buckets are UTC calendar days whatever the database time zone.
  - The model catalog reports `approved`.
- Dashboard:
  - Model providers: write-only API keys, connection tests, model discovery, circuit state.
  - Models: capabilities, pricing and cost basis, priority, approval, RPM limit, default reasoning effort.
  - A streaming Playground: a chosen model or automatic routing, fallbacks, reasoning control, labeled
    simulated output, route attempts, tokens, cost, latency, and time to first token.
  - LLM usage: summary, requests per UTC day, per-model table, request list, and budgets.
  - An AI gateway card on the overview.
- Playwright:
  - The gateway flow through the edge (simulated provider → model → streamed answer → usage).
  - An opt-in spec that runs it against a real LM Studio model.
  - README screenshots for the new pages, including a real LM Studio answer.

### Changed
- The LLM gateway's and MCP hub's SSRF guards check loopback before reserved ranges, so IPv6 `::1` is accepted when
  loopback is explicitly allowed.
- Agent executions clear their previous pause or failure code when they run again.
- `nexus_service.AuthContext` carries the delegation's acting service and the subject type (user or service account).
- Agent and skill definitions are owned by the agent engine instead of the control plane (ADR-0022).
- Coverage for the agent engine traces SQLAlchemy's greenlets, so lines after `await` are measured.
- A workspace is addressable with any workspace-level permission instead of only `workspace:read`, so API
  keys scoped to `model:invoke` can call the gateway.

### Security
- Provider credentials are encrypted with AES-256-GCM, bound to their organization and provider, and
  accepted write-only (ADR-0016).
- Provider URLs are checked before configuration and before every call. Link-local, metadata, and
  unspecified addresses are always rejected. Loopback is rejected by default and in production.
- API keys can no longer remove their owner from an organization through the self-removal path.
- Container images apply OS security updates at build time; the control-plane runtime image no longer
  contains pip; base images updated to `python:3.13.18-slim-trixie`, `node:26.14.0-alpine`, and
  `nginxinc/nginx-unprivileged:1.31.7-alpine`. Trivy reports no fixable HIGH/CRITICAL vulnerabilities in
  the lockfiles, Dockerfiles, or the three images.
- The edge is the single source of `X-Content-Type-Options`, `Referrer-Policy`, and `X-Frame-Options`
  (duplicate upstream copies are hidden).
- The workflow bridge runs Spring Boot 4.1.4 and Flowable 8.0.0 instead of 3.5.16 and 7.2.0, which removes the
  accepted `spring-webmvc` CVEs and the pinned Tomcat and Jackson versions. Flowable upgrades its database on first
  start; back up `nexus_flowable` before deploying.
- CI image builds always rerun the runtime stage, so OS security updates are no longer served from a stale cache layer.
- The Helm chart's development infrastructure pods run as non-root with a read-only root filesystem.
