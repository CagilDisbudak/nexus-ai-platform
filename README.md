<p align="center">
  <img src="docs/assets/nexusai-mark.svg" alt="NexusAI" width="72" height="72" />
</p>

<h1 align="center">NexusAI</h1>

<p align="center"><strong>From business requirements to intelligent execution.</strong></p>

<p align="center">
  A self-hosted, multi-tenant enterprise platform for AI agents, knowledge, tools, and workflows —
  built with explicit security boundaries, real verification, and honest documentation.
</p>

---

> **Project status: Phase 3 (knowledge engine) complete; Phase 4 next.** The control plane (identity,
> tenancy, access control, audit), the LLM gateway, the knowledge engine (documents and cited answers), and
> the dashboard are implemented and tested. Agents, MCP tools, and workflows arrive in Phases 4–10 as
> described in the [roadmap](ROADMAP.md). Nothing in
> this README describes functionality that does not exist yet unless it is explicitly marked as planned.

<p align="center">
  <img src="docs/assets/screenshots/02-overview.png" alt="NexusAI workspace overview with organization summary, AI gateway usage, and recent audit activity" width="900" />
</p>

## Why NexusAI

Organizations want to connect documents, repositories, APIs, and business processes to AI agents without
giving up control. NexusAI is designed around that constraint:

- **Tenant isolation first.** Every resource belongs to an organization and workspace; isolation is enforced
  in the backend and proven by cross-tenant tests.
- **Security outside the model.** Authentication, authorization, tool policy, approvals, and budgets are
  deterministic code — never delegated to an LLM.
- **One responsibility per technology.** Django for the control plane, FastAPI + LangGraph for AI
  execution, Flowable for BPMN, Kafka for domain events, RabbitMQ/Celery for jobs, PostgreSQL as the source
  of truth ([technology matrix](ARCHITECTURE.md#8-technology-responsibility-matrix)).
- **Verifiable claims.** Tests run against real PostgreSQL; benchmarks and integrations are reported as
  measured or explicitly untested.

## What works today

| Area | Capabilities |
|---|---|
| LLM gateway | One API for local and cloud models through the LiteLLM SDK: LM Studio, Ollama, and OpenAI-compatible servers (verified with LM Studio), plus OpenAI, Anthropic, Gemini, and Bedrock (configured, not yet live-verified). JSON or streaming (SSE) responses, structured output, tool definitions, reasoning control |
| Routing and resilience | Model aliases with fallbacks, or routing by priority, latency, cost, or quality. A workspace's data classification is enforced before routing and before every fallback. Retries with backoff and jitter, circuit breakers, per-model rate limits |
| Budgets and usage | Organization and user budgets reserved before any provider call, safe under concurrency. Every request records tokens, cost (provider price or labeled operational estimate), latency, and time to first token |
| Model security | Provider credentials encrypted with AES-256-GCM and never returned. Provider URLs checked against SSRF. Gateway actions recorded in the control plane's audit trail |
| Simulated provider | A deterministic provider for offline development and resilience demonstrations, labeled `simulated` in every response, with fault injection |
| Knowledge bases | Upload PDF, DOCX, Markdown, text, HTML, and CSV (type checked from content, unsafe files rejected); background ingestion with live progress, retries, versions, and deduplication; fixed, recursive, token, and Markdown-heading chunking; local embeddings (sentence-transformers MiniLM on ONNX Runtime), no download at runtime |
| Cited answers | Questions answered only from a workspace's documents, with citations to document, version, section, page, and passage. Generative answers go through the LLM gateway (permissions, budgets, data classification apply); extractive answers quote passages without a model. Unsupported questions get an explicit insufficient-evidence response; invented citations are removed |
| Tenant-safe retrieval | Every vector query carries the organization and workspace filter in Qdrant, and every hit is re-checked in PostgreSQL; cross-tenant tests prove isolation |
| Authentication | Registration and login (Argon2id), RS256 access tokens bound to server-side sessions, rotating refresh tokens with reuse detection, logout, session management, password change that revokes other sessions, JWKS endpoint, rate limiting |
| Tenancy | Organizations with a default workspace, memberships, workspaces with data classification |
| Access control | Eight system roles, granular `resource:action` permissions, organization- and workspace-scoped role assignments, escalation prevention, last-administrator protection, platform administrators without implicit tenant access |
| API keys | Personal keys with scopes limited to the owner's permissions, optional workspace binding, expiry, revocation; secrets stored as keyed hashes |
| Audit | Append-only audit trail (API, ORM guard, PostgreSQL trigger), keyed integrity hashes, redaction, retention purge, filtered queries |
| Platform | Structured JSON logs with correlation IDs, RFC 9457 problem details, OpenAPI schema, health probes, hardened containers, CI with security scanning |
| Dashboard | Sign-in, onboarding, organization and workspace switching, members and roles, workspaces, API keys, audit log, sessions and security settings; model providers and models, a streaming Playground, LLM usage and budgets; knowledge bases with uploads, ingestion progress, versions, chunks, and an Ask panel with clickable citations |

### Screenshots

Captured from the running application with synthetic data
(`NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots` regenerates them). The
Playground and knowledge answers are real output from a local model (Qwen 3.6 35B-A3B in LM Studio).

<table>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/13-knowledge-answer.png" alt="Question answered from a knowledge base by a local model, with clickable citations to the exact passages" /><br /><sub>Answers from your documents, with citations to the exact passages</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/12-knowledge-base.png" alt="Knowledge base with ready documents, embedding model, chunking settings, and upload area" /><br /><sub>Knowledge base: uploads, ingestion status, embedding and chunking settings</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/10-playground.png" alt="Playground streaming a real answer from a local LM Studio model with token usage, a labeled cost estimate, and latency" /><br /><sub>Playground: a real local model, with tokens, labeled cost estimate, and latency</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/09-model-providers.png" alt="Model providers and models with circuit state, data classification, capabilities, and pricing" /><br /><sub>Model providers and models with circuit state and data classification</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/11-llm-usage.png" alt="LLM usage with provider cost and local estimates reported separately, and budgets" /><br /><sub>LLM usage and budgets; provider charges and local estimates kept apart</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/07-audit-log.png" alt="Append-only audit log with filters" /><br /><sub>Append-only audit log with filters</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/03-team-members.png" alt="Team members with organization- and workspace-scoped roles" /><br /><sub>Team members with organization- and workspace-scoped roles</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/06-api-keys.png" alt="Scoped personal API keys" /><br /><sub>Scoped personal API keys</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/05-roles-and-permissions.png" alt="Role and permission matrix" /><br /><sub>System roles and the permission matrix</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/04-workspaces.png" alt="Workspaces with data classification" /><br /><sub>Workspaces, each with its own data classification</sub></td>
  </tr>
</table>

## Architecture

```mermaid
flowchart LR
    browser["Browser"] --> edge["Edge (NGINX)"]
    client["API clients<br/>(API keys)"] --> edge
    edge --> dash["Dashboard<br/>(React SPA, NGINX)"]
    edge --> cp["Control plane<br/>(Django + DRF)"]
    edge -- "/api/v1/llm, model APIs" --> gw["LLM gateway<br/>(FastAPI + LiteLLM SDK)"]
    edge -- "/api/v1/knowledge" --> ke["Knowledge engine<br/>(FastAPI)"]
    gw -- "authorize caller,<br/>deliver audit events" --> cp
    ke -- "authorize, audit" --> cp
    ke -- "generative answers<br/>(caller's credential)" --> gw
    ke -- "jobs" --> mq[["RabbitMQ"]] --> kw["Knowledge worker<br/>(Celery, ONNX embeddings)"]
    cp --> pg[("PostgreSQL 18<br/>nexus_control · nexus_gateway · nexus_knowledge")]
    gw --> pg
    ke --> pg
    kw --> pg
    ke --> qd[("Qdrant<br/>vectors")]
    kw --> qd
    kw --> s3[("SeaweedFS (S3)<br/>uploaded files")]
    cp --> redis[("Redis 8<br/>rate limits")]
    gw --> models["Local models (LM Studio, Ollama)<br/>and cloud providers"]
```

The LLM gateway and the knowledge engine own their databases and never decide who a caller is: they forward
the caller's credential to the control plane's internal authorization API and deliver audit events through a
transactional outbox ([ADR-0014](docs/adr/0014-service-to-service-authorization-and-audit.md)). Ingestion runs
as idempotent background jobs ([ADR-0018](docs/adr/0018-knowledge-ingestion-pipeline.md)); retrieval is
tenant-scoped in Qdrant and re-checked in PostgreSQL ([ADR-0019](docs/adr/0019-qdrant-vector-retrieval.md)).

The full target architecture — seven logical planes, deployment units, data ownership, and consistency
model — is described in [ARCHITECTURE.md](ARCHITECTURE.md). Key decisions are recorded as
[architecture decision records](docs/adr/README.md).

## Quick start

**Prerequisites:** Docker with Docker Compose v2 (about 2 GB of free memory for the core environment) and
`make`. No cloud account or API key is required.

```sh
git clone <repository-url> nexus-ai-platform && cd nexus-ai-platform
make up          # creates .env with generated secrets, builds images, starts the core environment
```

Open <http://localhost:8300>, create an account, and create your first organization. Interactive API
documentation is available at <http://localhost:8300/api/v1/docs> (control plane) and
<http://localhost:8300/api/v1/llm/docs> (LLM gateway), and <http://localhost:8300/api/v1/knowledge/docs>
(knowledge engine).

| Service | Address |
|---|---|
| Dashboard and API (edge) | <http://localhost:8300> |
| Control plane (direct, development) | <http://127.0.0.1:8301> |
| LLM gateway (direct, development) | <http://127.0.0.1:8302> |
| Knowledge engine (direct, development) | <http://127.0.0.1:8303> |
| RabbitMQ / Qdrant / object storage (S3) | `127.0.0.1:56372` / `127.0.0.1:56333` / `127.0.0.1:56390` |
| PostgreSQL / Redis | `127.0.0.1:55432` / `127.0.0.1:56379` |

Ports are configurable in `.env`. `make down` stops the environment; data volumes are kept. The generated
`.env` raises the registration rate limit to 60 per hour because every local request reaches the API from
the same Docker gateway address; the secure default outside `.env` is 5 per hour.

### Use a local model

1. Start the server in LM Studio (or run Ollama) on the host and load a model.
2. In the dashboard, open **Model providers → Add provider** and choose LM Studio. The gateway runs in Docker,
   so the default URL is `http://host.docker.internal:1234/v1`, not `localhost`.
3. Use **Discover models** to add a model, then open the **Playground**.

Without a local model, add the built-in deterministic provider: it works offline and labels every response as
simulated.

To grant yourself platform administration (an installation-level role without tenant data access):

```sh
docker compose exec control-plane nexus-control-plane create_platform_admin --email you@example.com
```

## Development

```sh
make install     # uv sync + pnpm install from lockfiles
make dev-api     # Django on the host (port 8301) against the Compose databases
make dev-gateway # LLM gateway on the host (port 8302) against the Compose database and control plane
make dev-knowledge         # knowledge engine API on the host (port 8303) against the Compose services
make dev-knowledge-worker  # ingestion worker on the host
make dev-web     # Vite dev server (port 8305) proxying /api to the control plane and gateway
make check       # lint, type checks, tests, build, OpenAPI drift check
make help        # all targets
```

| Path | Contents |
|---|---|
| `apps/control-plane` | Django control plane (`nexus_control`: `accounts`, `tenancy`, `iam`, `audit`, `common`) |
| `apps/dashboard` | React + TypeScript dashboard |
| `services/llm-gateway` | LLM gateway (`nexus_gateway`: providers, routing, resilience, budgets, usage) |
| `services/knowledge-engine` | Knowledge engine (`nexus_knowledge`: ingestion, chunking, embeddings, retrieval, cited answers) |
| `packages/nexus-service` | Shared FastAPI building blocks (request context, problem details, authorization, audit outbox) |
| `packages/nexus-common` | Shared Python utilities (UUIDv7, structured logging, redaction) |
| `packages/nexus-testing` | Shared pytest plugin (real PostgreSQL via Testcontainers) |
| `infrastructure/docker` | Edge NGINX configuration, PostgreSQL provisioning |
| `docs` | ADRs, architecture, API conventions and OpenAPI schema, security |

## Testing

| Suite | Command | Notes |
|---|---|---|
| Backend | `make test-backend` | Pytest on real PostgreSQL 18 (Testcontainers, or `NEXUS_DATABASE_URL` / `NEXUS_GATEWAY_DATABASE_URL`). Control plane: authentication, authorization, cross-tenant isolation, concurrency, audit immutability. Gateway: routing and fallback, circuit breakers, concurrent budget reservations, data classification, LiteLLM over real HTTP. Knowledge engine (real Qdrant; SeaweedFS for S3): extraction, chunking, ingestion failures and retries, versions, cross-tenant retrieval, cited answers; opt-in run with the real embedding model (`NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1`). Coverage gate 80% |
| Frontend | `make test-frontend` | Vitest + Testing Library (API client token refresh, route guards, forms) |
| End-to-end | `make test-e2e` | Playwright against the running stack: onboarding (register → organization → workspace → members → sign out) the gateway flow (simulated provider → model → streamed Playground answer → usage), and the knowledge flow (create knowledge base → upload → ready → cited answer → insufficient evidence). An opt-in spec runs the gateway flow against a real LM Studio model (`NEXUS_E2E_LM_STUDIO_URL`, `NEXUS_E2E_LM_STUDIO_MODEL`) |
| Security | `make security` | Bandit and Trivy |

## Security model

Passwords use Argon2id; access tokens are short-lived RS256 JWTs bound to revocable sessions; refresh tokens
rotate and live in `HttpOnly`, `SameSite=Strict` cookies; API keys are hashed and scope-limited; every query
on tenant data is scoped to the caller's organization; audit events are append-only. Model provider
credentials are encrypted with AES-256-GCM and never returned, and the LLM gateway authorizes every call
through the control plane and enforces each workspace's data classification before routing. Details:
[identity and access](docs/security/identity-and-access.md), [security policy](SECURITY.md).
NexusAI makes no regulatory compliance claims.

## Roadmap

| Phase | Theme | Status |
|---|---|---|
| 0 | Architecture and planning | Done |
| 1 | Foundation: identity, tenancy, RBAC, audit, dashboard shell, CI | Done |
| 2 | LLM gateway (LiteLLM, local models via LM Studio/Ollama, budgets, fallbacks) | Done |
| 3 | Knowledge engine (ingestion, embeddings, Qdrant, cited RAG) | Done |
| 4 | Agent engine (LangGraph, checkpoints, skills, live timeline) | Planned |
| 5 | MCP integration hub and human approvals | Planned |
| 6 | Code intelligence and the Agentic SDLC demonstration | Planned |
| 7 | Advanced RAG strategies and evaluation lab | Planned |
| 8 | Visual workflows, Kafka events, Flowable BPMN, sagas | Planned |
| 9 | Observability (OpenTelemetry, Prometheus, Grafana, Langfuse) | Planned |
| 10 | Optional AWS integration (Bedrock, AgentCore) | Planned |
| 11 | Kubernetes, Helm, load testing, release | Planned |

Acceptance criteria for every phase are listed in [ROADMAP.md](ROADMAP.md); current work is tracked in
[TASKS.md](TASKS.md).

## Known limitations

- Agents, MCP tools, and workflows are not implemented yet (Phases 4–8). Advanced retrieval (hybrid, reranking,
  GraphRAG) and evaluation arrive in Phase 7.
- Scanned PDFs without a text layer are rejected (no OCR). The default embedding model is English-only.
- The OpenAI, Anthropic, Gemini, and Bedrock providers are configured through LiteLLM but have not been
  verified against live accounts. Local inference was verified with LM Studio.
- Circuit-breaker and latency state is kept per gateway process. Shared state for several replicas is
  planned for Phase 11. Response caching is not implemented yet.
- Adding a member requires the person to have registered first, which reveals to organization
  administrators whether an email is registered. Invitation links are planned for Phase 5.
- Email verification and password reset require a notification service (planned).
- Audit integrity hashes detect modified rows but not deletion by a database superuser; export to write-once
  storage is planned for Phase 11.
- The enterprise profile (Kafka, Elasticsearch, Neo4j, Flowable) will need considerably more memory than
  the core environment.

## Contributing

Contributions are welcome — please read [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as
described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) for original NexusAI code. Third-party dependencies remain under their own licenses; a full
license inventory will be published before the first release.
