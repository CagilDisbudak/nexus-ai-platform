# NexusAI Architecture

| | |
|---|---|
| Status | Living document — baseline v1 (Phase 0). Sections marked **Planned** describe intended design that is not implemented yet. |
| Decisions | Individual decisions are recorded as ADRs in [docs/adr](docs/adr/README.md). |
| Detail docs | [Data model](docs/architecture/data-model.md) · [Event contracts](docs/architecture/event-contracts.md) · [API conventions](docs/api/conventions.md) · [Identity and access](docs/security/identity-and-access.md) |

## 1. Principles

1. **Vertical slices before breadth.** Each phase ships a working, tested path through UI, API, and data.
2. **Logical planes are not deployment units.** The brief defines seven logical planes. They start in a
   small number of deployable services with strict module boundaries and split along existing seams only
   when scaling, isolation, or team ownership justifies it ([ADR-0011](docs/adr/0011-deployment-units-and-service-boundaries.md)).
3. **PostgreSQL is the transactional source of truth.** Vector indexes, lexical indexes, graphs, caches,
   and event streams are derived and rebuildable ([ADR-0007](docs/adr/0007-postgresql-source-of-truth.md)).
4. **Security is enforced by deterministic code, outside any model.** Authentication, authorization,
   tenant scoping, tool policy, approvals, and budgets never depend on model behavior.
5. **One responsibility per technology.** Every dependency has a documented role (§8). Optional
   technologies are enabled by Compose profiles, never required by the default installation
   ([ADR-0012](docs/adr/0012-optional-technologies-and-compose-profiles.md)).
6. **Honest verification.** The documentation reports what was executed and measured; targets, plans, and
   untested templates are labeled as such.

## 2. System context

```mermaid
flowchart LR
    user["People<br/>(developers, AI engineers,<br/>operators, reviewers)"]
    client["API clients<br/>(API keys, SDK)"]
    subgraph nexus["NexusAI (self-hosted)"]
        edge["Edge (NGINX)"]
        dash["Dashboard (React SPA)"]
        cp["Control plane (Django)"]
        ai["AI execution plane (FastAPI + LangGraph)"]
        kn["Knowledge plane (FastAPI + Celery)"]
        integ["Integration plane (MCP hub)"]
        bpm["Business workflow plane (Spring Boot + Flowable)"]
        data[("PostgreSQL · Redis · Qdrant ·<br/>Elasticsearch · Neo4j · Object storage")]
        bus[["Kafka (domain events) ·<br/>RabbitMQ (jobs)"]]
    end
    llm["LLM providers<br/>(LM Studio, Ollama, OpenAI, Anthropic,<br/>Gemini, Bedrock)"]
    ext["External systems<br/>(GitHub, Jira, Figma, Kubernetes,<br/>REST APIs, MCP servers)"]
    aws["Optional AWS<br/>(Bedrock, AgentCore)"]
    obs["Observability<br/>(Langfuse, OTel, Prometheus, Grafana)"]

    user --> edge --> dash
    client --> edge
    edge --> cp & ai & kn
    ai --> integ --> ext
    ai --> llm
    kn --> llm
    ai & kn & cp & bpm --> data
    cp & ai & kn & bpm <--> bus
    ai -. optional .-> aws
    nexus -. telemetry .-> obs
```

## 3. Logical planes

| Plane | Responsibilities | Core technology | Phase |
|---|---|---|---|
| Control plane | Authentication, authorization, organizations, workspaces, roles, API keys, audit records, agent and workflow definitions, approvals, feature flags, settings | Django, DRF, PostgreSQL, Redis | P1 → P8 |
| AI execution plane | LLM gateway, agent execution, LangGraph state and checkpoints, tool calling, context management, streaming, budgets and runtime limits | FastAPI, LangGraph, LangChain, LiteLLM, PostgreSQL, Redis | P2, P4, P6 |
| Knowledge plane | Ingestion, extraction, chunking, embeddings, vector/lexical/hybrid/graph retrieval, citations, repository indexing, document versions, evaluations | FastAPI, Celery, RabbitMQ, Qdrant, Elasticsearch, Neo4j, object storage | P3, P6, P7 |
| Business workflow plane | BPMN processes, human tasks, timers, escalation, compensation, long-running workflows | Flowable, Spring Boot, PostgreSQL | P8 |
| Integration plane | MCP server registry, tool discovery, tool policy and approvals hand-off, credentials, webhooks, integration health | Python, official MCP SDK, FastAPI | P5 |
| Event and background processing | Durable domain events (Kafka) and background jobs (Celery on RabbitMQ), outbox relay, dead-letter handling | Kafka, RabbitMQ, Celery | P3, P8 |
| Observability plane | Logs, traces, metrics, agent traces, token usage, cost, evaluations, SLOs | OpenTelemetry, Prometheus, Grafana, Langfuse, optional LangSmith | P1 (logs), P9 |

## 4. Deployment units

Deployment units are the processes that actually run. The table lists the current unit set and the
planned additions; a unit is created only in the phase that gives it real behavior.

| Unit | Kind | Technology | Owns data (database) | Profile | Phase | Status |
|---|---|---|---|---|---|---|
| `edge` | Reverse proxy | NGINX 1.31 mainline (unprivileged, patched at build) | — | core | P1 | Implemented |
| `dashboard` | Static SPA | React, Vite, NGINX | — | core | P1 | Implemented |
| `control-plane` | API service | Django, DRF, Gunicorn | `nexus_control` | core | P1 | Implemented |
| `postgres` | Database server | PostgreSQL 18 | hosts one database per owning service | core | P1 | Implemented |
| `redis` | Cache / coordination | Redis 8 | ephemeral only | core | P1 | Implemented |
| `llm-gateway` | API service | FastAPI, LiteLLM SDK, SQLAlchemy 2.1, Alembic | `nexus_gateway` (providers, models, budgets, usage, outbox) | core | P2 | Implemented |
| `knowledge-engine` + `knowledge-worker` | API + Celery worker | FastAPI, Celery, fastembed (ONNX), Tree-sitter, SQLAlchemy 2.1, Alembic | `nexus_knowledge` (knowledge bases, documents, versions, chunks; repositories, versions, code files, symbols, edges, dependencies (P6); outbox) + Qdrant collections + object storage | core | P3/P6 | Implemented |
| `rabbitmq` | Job broker | RabbitMQ 4.4 | queue state | core | P3 | Implemented |
| `qdrant` | Vector store | Qdrant 1.20 | derived vectors | core | P3 | Implemented |
| `object-store` | Object storage (S3 API) | SeaweedFS 4.56 | uploaded originals | core | P3 | Implemented |
| `agent-engine` + `agent-worker` | API + Celery worker | FastAPI, LangGraph 1.2 (PostgreSQL checkpointer), Celery, SQLAlchemy 2.1, Alembic | `nexus_agents` (agents, skills, executions, events, tool invocations, artifacts, memory, checkpoints, outbox) | core | P4 | Implemented |
| `mcp-hub` + `mcp-demo-server` | Integration service + MCP server | FastAPI, MCP Python SDK 2.3 (Streamable HTTP, stdio), SQLAlchemy 2.1, Alembic | `nexus_integrations` (servers, encrypted credentials, tools and policies, invocations, outbox); the demo server keeps its own SQLite state | core | P5 | Implemented |
| `sandbox-runner` + `docker-proxy` + `sandbox-image` | Isolated execution | FastAPI, Docker SDK through a restricted socket proxy, ephemeral hardened containers (ADR-0030) | `nexus_sandbox` (sandboxes, runs with parsed test and scan results, file-change records, outbox) | core | P6 | Implemented (single-tenant boundary; production boundary documented) |
| `kafka` + `kafka-init` + `domain-event-relay` | Event log and outbox relay | Apache Kafka 4.4 (KRaft, single node), confluent-kafka producer in the control plane's relay | derived event stream (`nexus.approvals.v1`) | enterprise | P8 | Implemented (ADR-0037) |
| `elasticsearch` | Lexical index (BM25 for hybrid retrieval) | Elasticsearch 9.5 | derived index | enterprise | P7 | Implemented (ADR-0034) |
| `neo4j` | Graph store (entity graph for GraphRAG, code graph projection) | Neo4j 2026 Community | derived graph projection | enterprise | P7 | Implemented (ADR-0034) |
| `workflow-bridge` | BPM service | Spring Boot 3.5, Flowable 7.2 (process and external-job REST behind a service-token filter) | `nexus_flowable` (Flowable engine tables) | enterprise | P8 | Implemented (ADR-0036) |
| `workflow-worker` | Workflow node execution | FastAPI, httpx, aiokafka, SQLAlchemy 2.1, Alembic | `nexus_workflows` (job records, pending approvals, saga steps, processed events, dead letters, outbox) | enterprise | P8 | Implemented (ADR-0036–0038) |
| `otel-collector`, `prometheus`, `grafana`, `langfuse` | Observability | — | telemetry stores | observability | P9 | Planned |

Ownership rule: a database is written by exactly one deployment unit. Other units obtain data through that
unit's API or through published events ([ADR-0007](docs/adr/0007-postgresql-source-of-truth.md),
DATA-002). All databases may share one PostgreSQL server in local environments; each has its own login role
with privileges limited to its own database.

## 5. Key flows

### 5.1 Authentication (implemented in P1)

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser (dashboard)
    participant E as Edge
    participant C as Control plane
    participant DB as PostgreSQL
    B->>E: POST /api/v1/auth/login {email, password}
    E->>C: proxy (X-Forwarded-For, X-Request-ID)
    C->>DB: verify Argon2id hash, create AuthSession + RefreshToken (jti)
    C-->>B: 200 {access_token (RS256, 10 min)} + Set-Cookie: refresh (HttpOnly, SameSite=Strict, Path=/api/v1/auth)
    B->>E: GET /api/v1/organizations (Authorization: Bearer access)
    E->>C: proxy
    C->>DB: one query: session (not revoked) + user (active)
    C-->>B: 200 organizations the user belongs to
    B->>E: POST /api/v1/auth/refresh (cookie)
    C->>DB: lock RefreshToken row; rotate (mark used, issue child); reuse outside leeway ⇒ revoke session
    C-->>B: 200 {new access_token} + rotated cookie
```

Other services forward the caller's credential (access token or API key) to the control plane's
service-authenticated `POST /internal/v1/authorize`, which returns the principal, the effective permissions at
the requested scope, and the workspace's data classification; decisions are cached for at most 30 seconds
([ADR-0014](docs/adr/0014-service-to-service-authorization-and-audit.md)). Their audit events reach the
control plane's audit log through a transactional outbox. JWKS stays published for resource servers that
validate tokens locally. Details: [ADR-0009](docs/adr/0009-authentication-tokens-and-sessions.md) and
[identity-and-access.md](docs/security/identity-and-access.md).

### 5.1a LLM request (implemented in P2)

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (dashboard / API key)
    participant E as Edge
    participant G as LLM gateway
    participant CP as Control plane
    participant DB as nexus_gateway
    participant P as Provider (LM Studio, cloud, simulated)
    C->>E: POST /api/v1/llm/chat/completions (workspace_id, model or routing)
    E->>G: proxy (unbuffered for SSE)
    G->>CP: POST /internal/v1/authorize (forwarded credential, workspace)
    CP-->>G: permissions + data classification (cached ≤ 30 s)
    G->>G: candidates filtered by classification, capabilities, context window
    G->>DB: reserve budget (SELECT … FOR UPDATE)
    G->>P: call via LiteLLM (retries, circuit breaker, fallback before first token)
    P-->>G: completion / stream
    G->>DB: settle budget + usage record (shielded on disconnect)
    G-->>C: response with nexus metadata (route, simulated, cost basis, tokens)
```

### 5.2 Authorized request inside a tenant (implemented in P1)

1. The authentication class verifies the token (or API key) and loads the principal.
2. The view resolves the target organization or workspace from the URL or the resource itself.
3. The authorization service computes effective permissions for `(principal, organization, workspace)`
   from scoped role assignments (cached per request); API key scopes are intersected with the owner's
   current permissions.
4. Non-members receive `404`; members without the permission receive `403`.
5. Querysets are always filtered by the resolved organization (and workspace). State changes and their audit
   events commit in the same transaction.

### 5.3 Agent execution (implemented in P4)

1. The caller submits `POST /api/v1/agents/executions` with an `Idempotency-Key`. The agent engine authorizes
   `agent:execute` and `model:invoke` through the control plane, resolves the agent version (owned by the agent
   engine, ADR-0022), and computes the scopes the agent tree needs.
2. The control plane issues a **delegation token** bound to the caller, workspace, and those scopes. The agent
   engine stores it encrypted, persists the execution (`QUEUED`), its first timeline events, and an audit
   event in one transaction, and enqueues the run on RabbitMQ.
3. An agent worker claims the execution and runs its LangGraph graph (model node ⇄ tools node) with a
   PostgreSQL checkpointer. Model calls go to the LLM gateway, and knowledge searches to the knowledge engine,
   with the delegation token, so the requester's permissions, data classification, and budgets apply.
4. Every tool call is checked against the agent's tools and re-authorized; side effects are keyed by the tool
   invocation ID. `delegate_to_agent` runs a child execution (Research) inline, in parallel when the model
   asks for several.
5. Events stream to the dashboard over SSE from `execution_events`; audit events leave through the outbox to
   the control plane. A crashed worker's execution is taken over after its heartbeat goes stale and resumes
   from the last checkpoint (ADR-0023).

MCP tools join this flow through the hub (5.4).

### 5.5 Agentic SDLC (implemented in P6)

1. A repository is connected (sample, Git https URL, or archive). The knowledge worker snapshots it, analyzes it with
   Tree-sitter into a code graph with static and inferred relationships, and embeds symbols for search (ADR-0031).
2. The `sdlc` agent runs with `context.repository_id`. It delegates to Code Intelligence, Architect, Developer, QA,
   Security, Reviewer, and Documentation agents, which call code tools (knowledge engine) and sandbox tools (sandbox
   runner) with the execution's delegation token (ADR-0032).
3. The first sandbox tool creates one sandbox per root execution: a hardened container with no network, started
   through the restricted Docker proxy, holding the exact snapshot the analysis saw (ADR-0030). Tests and Bandit run
   there; their parsed results are recorded.
4. The plan and the final change are approved by people in the approval center; the pull request tool's arguments
   carry the exact patch, so the approval binds the code (ADR-0028). Exactly one pull request is created even when
   workers crash and retry.
5. `GET /executions/{id}/report` computes duration, model calls, tokens, cost, tool calls, approvals, test and scan
   results, pull requests, and audit actions from records.

### 5.6 Retrieval strategies and evaluation (implemented in P7)

1. A question reaches `POST /api/v1/knowledge/query` (one strategy) or `POST /api/v1/knowledge/playground` (several).
   Every strategy runs behind `run_strategy` (ADR-0033): dense search in Qdrant, BM25 in Elasticsearch, or entity
   search in Neo4j, with fusion, model-written queries, grades, or reranking as the strategy requires. Model calls go
   through the LLM gateway with the caller's credential.
2. Every hit is re-checked in PostgreSQL (tenant, knowledge base, current version) before it becomes a passage; the
   answer is composed with validated citations.
3. An evaluation run (`POST /api/v1/knowledge/evaluations/runs`) stores a delegation token (ADR-0022) and is executed
   by the knowledge worker: each dataset item × strategy goes through the same path, and the result is stored once
   with deterministic metrics and optional LLM-as-a-judge metrics (ADR-0035). Exports are built from the stored rows.

### 5.4 Tool call with approval (implemented in P5)

1. An agent (with its delegation token), a person, or an API key calls `POST /api/v1/integrations/tools/invoke`. The
   hub authorizes the caller through the control plane, resolves the reviewed and enabled tool, checks the category's
   permission (`tool:execute_read` or `tool:execute_write`), validates the arguments, and computes the SHA-256 hash
   of the canonical action (ADR-0026, ADR-0027).
2. If the category needs approval and no approval is given, the hub creates an approval request in the control plane
   (idempotent per agent step) and answers `409 approval_required`. The agent engine marks the call
   `waiting_approval`, moves the execution to `WAITING_FOR_APPROVAL`, and releases the worker.
3. A person with `approval:approve` (not the requester) approves in the approval center. The agent engine's poller
   sees the decision and re-queues the execution; the same call is repeated with the approval.
4. The hub consumes the approval (single use, same hash, same requester) and only then calls the MCP server over
   Streamable HTTP or an operator-approved stdio command, under a deadline and an output limit (ADR-0028).
5. The invocation and every decision are audited; outputs return to the model as untrusted data.


## 6. Identity, tenancy, and authorization

- **Tenancy hierarchy:** Organization → Workspace → workspace resources. Every tenant-owned row carries
  `organization_id`, and workspace resources also carry `workspace_id`.
- **Principals:** users (P1), API keys acting for their owner (P1), service accounts (P5), and the system.
- **Roles and permissions:** permissions are `resource:action` codes with a scope level (platform,
  organization, or workspace). System roles map to permission sets defined in code and synchronized to the
  database after migrations. Role assignments are scoped to the platform, an organization, or one workspace
  ([ADR-0010](docs/adr/0010-scoped-rbac-model.md)).
- **Isolation enforcement:** in the application layer for every query in P1, with automated cross-tenant
  tests. Datastores introduced later (Qdrant, Elasticsearch, Neo4j, object storage, Redis keys, Celery task
  payloads) must carry and enforce the tenant identifiers ([ADR-0008](docs/adr/0008-tenant-isolation.md)).
  PostgreSQL row-level security is evaluated as additional defense in depth in P11.
- **Platform administrators** manage the installation; they do not implicitly receive access to tenant data.

## 7. Data ownership and storage

| Data | Source of truth | Derived copies | Consistency |
|---|---|---|---|
| Users, sessions, organizations, memberships, workspaces, roles, API keys, audit events | `nexus_control` (PostgreSQL) | Redis throttle counters (ephemeral) | Strong (ACID) |
| Approval requests and decisions (append-only), service accounts, invitations (P5); workflow definitions, feature flags (P8) | `nexus_control` | — | Strong; decisions immutable (triggers) |
| MCP servers, encrypted credentials, tools and policies, invocation records (P5) | `nexus_integrations` | audit events (outbox) | Strong |
| Repositories, versions, code files, symbols, edges, dependencies (P6) | `nexus_knowledge` + object storage (snapshots) | Qdrant code vectors; Neo4j code graph projection (P7, enterprise, rebuildable) | Strong for the graph; eventual for vectors and the projection |
| Evaluation datasets, items, runs, results (P7) | `nexus_knowledge` | exports (generated on request) | Strong; results unique per run, item, and strategy |
| Sandboxes, runs, file-change records (P6) | `nexus_sandbox` | — (containers are ephemeral) | Strong |
| Model providers (encrypted credentials), models, budgets, usage records, outbox (P2) | `nexus_gateway` | aggregated summaries | Strong for budgets (row locks); audit delivery eventually consistent (outbox) |
| Documents, versions, chunks (with parent-child kinds, P7), ingestion jobs (P3) | `nexus_knowledge` + object storage | Qdrant vectors, Elasticsearch index, Neo4j entity graph (P7, enterprise) | Eventual for indexes (rebuildable with `rebuild-lexical`/`rebuild-graph`) |
| Agents, skills, executions, checkpoints, events, tool invocations, artifacts, memory (P4) | `nexus_agents` | audit events (outbox), Langfuse traces (P9) | Strong for state transitions and side effects; audit delivery eventually consistent |
| BPMN process state (P8) | `flowable` | — | Strong (Flowable transactions) |

Full schema and ER diagrams: [docs/architecture/data-model.md](docs/architecture/data-model.md).

## 8. Technology responsibility matrix

| Technology | Responsibility | Explicitly not used for | Profile | Phase | ADR |
|---|---|---|---|---|---|
| Django + DRF | Control plane APIs, identity, tenancy, RBAC, audit, definitions, approvals | Long-running AI execution, streaming inference | core | P1 | 0001 |
| FastAPI | Async AI execution, LLM gateway, knowledge and MCP APIs, SSE streams | Tenant administration | core | P2 | 0002 |
| LangGraph | Agent orchestration graphs, checkpoints, interrupts, parallel branches | BPMN business processes | core | P4 | 0003 |
| LangChain | Not used: models are reached through the LLM gateway and tools are NexusAI functions | Orchestration control flow | — | — | 0003, 0023 |
| LiteLLM (SDK only) | Provider translation for the LLM gateway | Tenant policy decisions (owned by NexusAI); the LiteLLM Proxy is not deployed | core | P2 | 0005, 0015 |
| Flowable + Spring Boot | BPMN lifecycle, timers, waits, call activities, error boundaries (human decisions go through the NexusAI approval center) | Agent reasoning loops, holding credentials | enterprise | P8 | 0004, 0036 |
| MCP SDK | Standardized tool, resource, and prompt integration | Bypassing tool policy | core | P5 | planned |
| PostgreSQL | Transactional source of truth for every service | Vector similarity search, event streaming | core | P1 | 0007 |
| Redis | Caching, rate-limit counters, ephemeral coordination, SSE fan-out | Source of truth, job broker, sole idempotency guard | core | P1 | 0007 |
| RabbitMQ + Celery | Background jobs: ingestion, embeddings, indexing, agent executions, scheduled evaluations, reports | Durable domain event log | core | P3 | 0006, 0018, 0023 |
| Kafka (confluent-kafka producer, aiokafka consumer) | Durable, replayable domain events between components | Task queues, request/response | enterprise | P8 | 0006, 0037 |
| Qdrant | Vector retrieval with mandatory tenant filters | Source of truth | core | P3 | 0019 |
| Elasticsearch | Lexical (BM25) retrieval for hybrid search | Source of truth, logs | enterprise | P7 | 0034 |
| Neo4j | Relationship exploration: GraphRAG entity graph and the code graph projection | Source of truth | enterprise | P7 | 0034 |
| Sentence Transformers models on ONNX Runtime (fastembed) | Local embeddings (P3) and cross-encoder reranking (P7) | — | core | P3/P7 | 0020, 0033 |
| Tree-sitter | Language-aware code parsing | — | core | P6 | planned |
| Pydantic | Schemas and validated configuration in Python services | — | core | P1 | — |
| structlog | Structured JSON logging with context variables | — | core | P1 | — |
| PyJWT + cryptography | RS256 JWT issuance and validation, JWKS | — | core | P1 | 0009 |
| Argon2 (argon2-cffi) | Password hashing (Argon2id) | — | core | P1 | 0009 |
| React, TypeScript, Vite | Dashboard SPA | — | core | P1 | — |
| Tailwind CSS + shadcn/ui (Radix) | Design system and accessible primitives | — | core | P1 | — |
| TanStack Query | Server state, caching, retries in the dashboard | Client-only UI state | core | P1 | — |
| Zustand | Client state (session token in memory, UI preferences) | Server data caching | core | P1 | — |
| React Router | Client-side routing | — | core | P1 | — |
| React Flow, Monaco, Recharts, bpmn-js | Workflow canvas, code inspection, charts, BPMN rendering (bpmn-js: bpmn.io license, watermark kept) | — | core/enterprise | P4–P8 | 0036 |
| NGINX | Edge routing (path-based) and static file serving | Application logic | core | P1 | 0011 |
| OpenTelemetry, Prometheus, Grafana | Traces, metrics, dashboards | Business data | observability | P9 | planned |
| Langfuse (default) / LangSmith (optional) | LLM traces, evaluations, prompt analytics | Source of truth for executions | observability | P9 | planned |
| Object storage (S3 API: SeaweedFS by default, AWS S3 or compatible) | Documents, artifacts, sandbox outputs | Metadata (PostgreSQL) | core | P3 | 0018 |
| AWS Bedrock / AgentCore | Optional managed models and agent runtime | Default local execution | cloud | P10 | planned |
| Testcontainers | Real PostgreSQL (and later Kafka, etc.) in integration tests | — | test | P1 | — |
| Playwright, Vitest, Pytest, Hypothesis | End-to-end, component, backend, and property-based tests | — | test | P1 | — |
| Ruff, Mypy, ESLint, Prettier, Bandit, Trivy, pre-commit | Code quality and security scanning | — | CI | P1 | — |
| Docker Compose, Kubernetes, Helm, Terraform | Local environments, cluster deployment, optional AWS infrastructure | Automatic cloud deployment | — | P1/P11 | 0012 |

## 9. Communication patterns

| Pattern | Used for | Guarantees |
|---|---|---|
| Synchronous REST (JSON, `/api/v1`) | Client ↔ services, service ↔ service queries and commands | Request/response; idempotency keys on side-effecting commands (P4+) |
| JWT bearer + JWKS | User identity across services | Local signature validation; session revocation enforced by the issuer and short access-token TTL |
| Internal authorization API (P2+) | Permission decisions for non-control-plane services | Short-TTL decision cache; documented revocation delay |
| SSE | Execution and ingestion progress streams (P3/P4) | Resumable with `Last-Event-ID` from persisted events |
| Celery on RabbitMQ (P3) | Background jobs with retries | At-least-once; idempotent tasks; dead-letter queue |
| Transactional outbox → Kafka (P8) | Domain events | At-least-once; consumer deduplication via processed-event records; per-key ordering |
| MCP (stdio, Streamable HTTP) (P5) | Tool, resource, prompt integration | Policy check and audit on every invocation |

Event envelope and catalog: [docs/architecture/event-contracts.md](docs/architecture/event-contracts.md).

## 10. Consistency model

- **ACID required:** identity, sessions and token rotation, role assignments, API keys, audit events
  (committed with the state change they describe), budget reservations, approval state transitions,
  idempotency records, outbox records, workflow definition versions.
- **Eventual consistency acceptable:** search indexes (Qdrant, Elasticsearch), graph projections (Neo4j),
  analytics and dashboards, Langfuse traces, cache entries. These are rebuildable from the source of truth.
- **Network partitions:** a service that cannot reach its source of truth fails closed for writes and
  authorization decisions (consistency over availability). Read-only derived views may serve stale data with
  freshness indicators. Details per resource are recorded in the P8 consistency ADR.

## 11. Security architecture (defense in depth)

| Layer | Controls (P1 unless noted) |
|---|---|
| Edge | Single entry point, request size limits, security headers and CSP for the SPA, no direct exposure of databases (bound to `127.0.0.1` locally) |
| Authentication | Argon2id, RS256 JWTs with algorithm allowlist, issuer/audience/type checks, session-bound access tokens, rotating refresh tokens with reuse detection, hashed API keys, throttled auth endpoints |
| Authorization | Server-side RBAC with scoped assignments, privilege-escalation checks, last-administrator protection, `404` for foreign tenants |
| Data | Tenant-scoped querysets, per-service database roles, no shared writes, secrets from environment/secret files only |
| Browser | Access token in memory only; refresh token in an `HttpOnly`, `SameSite=Strict`, path-scoped cookie; Origin validation and JSON-only parsing for cookie-authenticated endpoints; strict CORS allowlist |
| Audit | Append-only audit events (API, ORM guard, PostgreSQL trigger), keyed integrity hashes, sanitized metadata |
| AI-specific (P4/P5) | Instructions separated from untrusted content, tool policy outside the model, approval binding to argument hashes, sandboxing, egress restrictions |

Threat model and security documentation: [docs/security](docs/security/identity-and-access.md),
[SECURITY.md](SECURITY.md).

## 12. Observability

- **P1:** structured JSON logs (structlog) with `correlation_id`, principal, organization and request
  metadata; `X-Request-ID` propagated and returned; liveness and readiness endpoints.
- **P9:** OpenTelemetry traces across services, Prometheus metrics, Grafana dashboards, Langfuse traces for
  LLM and agent activity, SLI/SLO reporting with targets labeled separately from measurements.

## 13. Deployment profiles and ports

| Profile | Services | Status |
|---|---|---|
| core (default) | edge, dashboard, control-plane, postgres, redis (+ services from P2–P6 as they ship) | P1 implemented |
| enterprise | elasticsearch, neo4j (P7); kafka, kafka-init, domain-event-relay, workflow-bridge (Flowable), workflows-migrate, workflow-worker (P8); `make up-enterprise` | Implemented (P7–P8) |
| observability | otel-collector, prometheus, grafana, langfuse | Planned (P9) |
| cloud | AWS configuration for Bedrock/AgentCore (no automatic provisioning) | Planned (P10) |

Host ports are configurable in `.env`. Defaults avoid common development ports; infrastructure ports bind to
`127.0.0.1` only.

| Port (host) | Service | Notes |
|---|---|---|
| 8300 | edge | Dashboard and API entry point: <http://localhost:8300> |
| 8301 | control-plane | Direct API access for development (`127.0.0.1`) |
| 8305 | Vite dev server | `pnpm dev` in `apps/dashboard`, proxies `/api` to 8301 |
| 55432 | postgres | `127.0.0.1` only |
| 56379 | redis | `127.0.0.1` only |
| 8302 | llm-gateway | Direct gateway access for development (`127.0.0.1`) |
| 8303 | knowledge-engine | Direct knowledge API access for development (`127.0.0.1`) |
| 56372 / 56333 / 56390 | rabbitmq / qdrant / object-store (S3) | `127.0.0.1` only |
| 8304 | agent-engine | Direct agent API access for development (`127.0.0.1`) |
| 8306 / 8307 | mcp-hub / mcp-demo-server | Direct MCP hub API and demo MCP server access for development (`127.0.0.1`) |
| 8308 | sandbox-runner | Direct sandbox API access for development (`127.0.0.1`); `docker-proxy` has no host port |
| 8311 | workflow-worker (enterprise) | Dead-letter API for development (`127.0.0.1`); Kafka and the workflow bridge have no host port |
| 8309 / 8310 | neo4j (enterprise) | Neo4j Browser and Bolt on `127.0.0.1` for operators; Elasticsearch has no host port |

**Resource note:** the enterprise profile (Kafka, Elasticsearch, Neo4j, Flowable) measured about 4 GB of memory in
addition to the core profile on the development machine (memory limits: Elasticsearch and Neo4j 1 GB each, Kafka and
the workflow bridge 768 MB each). See [ROADMAP.md](ROADMAP.md) for the hardware
assumptions recorded during Phase 0.

## 14. Repository layout

The monorepo follows the brief's suggested structure, adjusted so that directories exist only when they
contain working code ([ADR-0011](docs/adr/0011-deployment-units-and-service-boundaries.md)).

```text
nexus-ai-platform/
├── apps/
│   ├── control-plane/        # Django control plane (P1)
│   └── dashboard/            # React SPA (P1)
├── services/
│   └── llm-gateway/          # FastAPI LLM gateway (P2)
├── packages/
│   ├── nexus-common/         # Framework-neutral utilities: UUIDv7, logging, redaction (P2)
│   └── nexus-testing/        # Shared pytest plugins (Testcontainers PostgreSQL) (P1)
├── infrastructure/
│   └── docker/               # Edge image and NGINX config, PostgreSQL provisioning (P1)
├── docs/
│   ├── adr/                  # Architecture decision records
│   ├── architecture/         # Data model, event contracts
│   ├── api/                  # API conventions, generated OpenAPI
│   └── security/             # Identity and access, threat model
├── scripts/                  # Developer scripts (environment bootstrap)
├── .github/workflows/        # CI pipelines
├── compose.yaml
├── pyproject.toml / uv.lock  # uv workspace (Python services and packages)
└── REQUIREMENTS.md, ARCHITECTURE.md, ROADMAP.md, TASKS.md, AGENTS.md, CLAUDE.md, ...
```

Planned directories (more `services/`, `agents/`, `skills/`, `rag/`, `mcp-servers/`, `workflows/`,
`integrations/`, `examples/`, `benchmarks/`, `evaluations/`, `infrastructure/{kubernetes,helm,terraform,monitoring}`)
are created in the phase that fills them.

## 15. Technology baseline (verified December 2026)

Versions were checked against PyPI, npm, and Docker Hub during Phase 0 (container tags re-verified at the end
of Phase 1) and are pinned in `uv.lock`, `pnpm-lock.yaml`, and Dockerfiles. Images apply operating-system
security updates at build time and are scanned with Trivy in CI. Rationale: [ADR-0013](docs/adr/0013-dependency-version-policy.md).

| Area | Choice | Notes |
|---|---|---|
| Python | 3.13 (images: `python:3.13.18-slim-trixie`) | Supported by every planned Python dependency |
| Django | 5.2.20 LTS | Django 6.1 is newer, but DRF-adjacent libraries (drf-spectacular, django-cors-headers, pytest-django) only declare support up to 6.0; 5.2 LTS has security support until April 2028 |
| DRF / drf-spectacular | 3.18.3 / 0.30.0 | OpenAPI generation |
| Auth | PyJWT 2.15.1, cryptography 51.0.1, argon2-cffi 25.1.0 | RS256 + Argon2id |
| Config / logging | pydantic-settings 2.16.4, structlog 26.1.0 | |
| Server | Gunicorn 27.0.1 (gthread) | |
| Type checking | mypy 1.19.x with django-stubs 5.2.9 | django-stubs 5.2.x restricts mypy to `<1.20` |
| Node / pnpm | Node 26 LTS (build image `node:26.14.0-alpine`) / pnpm 10.34 | |
| Frontend | React 19.3, TypeScript 6.0.3, Vite 8.4, Tailwind 4.3, React Router 8.5, TanStack Query 5.108, Zustand 5.1 | TypeScript 7 (native) is excluded because typescript-eslint supports `<6.1` |
| Frontend testing | Vitest 5.1, Testing Library 16, Playwright 1.65 | |
| Data | PostgreSQL 18.7, Redis 8.12.1 | PostgreSQL 19.0 is available but newly released |
| Edge and dashboard | NGINX 1.31.7 mainline (`nginxinc/nginx-unprivileged`) | Non-root; the 1.30.6 stable image ships NGINX CVEs fixed in 1.30.7, which has no image yet ([ADR-0013](docs/adr/0013-dependency-version-policy.md)) |
| LLM gateway (P2) | FastAPI 0.165.2, Starlette 1.10, SQLAlchemy 2.1.10, Alembic 1.20.1, LiteLLM 1.112.2 (SDK), httpx 0.29, uvicorn 0.55 | Verified at Phase 2 start; compromised LiteLLM 1.82.7/1.82.8 are absent from PyPI |
| Knowledge engine (P3) | Celery 5.7.0, qdrant-client 1.20.0, fastembed 0.9.1 (ONNX Runtime 1.32), pypdf 7.2.0, python-docx 1.2.0, boto3 1.44.19; images Qdrant 1.20.3, RabbitMQ 4.4.1, SeaweedFS 4.56 | Verified at Phase 3 start (2026-12-06); MinIO's community edition is archived (ADR-0018) |
| Agent engine (P4) | LangGraph 1.2.25, langgraph-checkpoint-postgres 3.2.1, psycopg 3.3.9, psycopg-pool 3.3.3, jsonschema 4.26.0, PyYAML 6.0.4, Celery 5.7.0 | Verified at Phase 4 start (2026-12-06) |
| Code intelligence and sandboxes (P6) | tree-sitter 0.27.0 with python 0.25.0, javascript 0.25.0, typescript 0.23.2, java 0.23.5; docker 7.2.0 (SDK); tecnativa/docker-socket-proxy v0.5.0; dashboard monaco-editor 0.58.0, @monaco-editor/react 4.7.0, @xyflow/react 13.0.3 | Verified at Phase 6 start (2026-12-06); Monaco bundled locally (no CDN) |
| MCP hub (P5) | MCP Python SDK 2.3.0 (`mcp`, `mcp-types`, `httpx2`), protocol 2026-07-28 with fallback to the initialize handshake | Verified at Phase 5 start (2026-12-06); `ping` is no longer part of the protocol |

## 16. Constraints and open decisions

| Topic | Status |
|---|---|
| Sandbox isolation technology | Decided in P6 (ADR-0030): hardened containers through a restricted Docker proxy for single-tenant and development use; public multi-tenant use requires gVisor/Kata/Firecracker or a dedicated sandbox host (documented, not implemented) |
| Code graph storage | Decided in P6 (ADR-0031): PostgreSQL is the source of truth; the Neo4j projection shipped in P7 (ADR-0034, enterprise profile) |
| Domain event transport in the core profile (Kafka is enterprise-only) | Decide in P8: outbox relay to Kafka when enabled, otherwise to Celery-dispatched handlers with the same envelope and idempotency rules |
| PostgreSQL row-level security as tenant-isolation defense in depth | Evaluate in P11 |
| Developer machine used for Phase 0–2 | Apple M-series (arm64), 32 GB RAM; Docker Desktop VM limited to ~7.7 GB and shared with other running projects. Running a 19 GB local model alongside it caused 12 GB of swap and ~46 s time to first token (infrastructure-bound, not model-bound) |
| Developer machine since Phase 3 | Docker Desktop VM raised to 12 GB (still shared with other projects). In the Phase 4 live run, loading the 20 GB local model raised swap to 14 GB; the first model call took ~58 s, later calls 4–30 s |
| LLM gateway image size (~870 MB, LiteLLM provider SDKs) | Slimming (optional extras, distroless runtime) to be evaluated in P11 |
