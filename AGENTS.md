# AGENTS.md — Instructions for coding agents working on NexusAI

NexusAI (`nexus-ai-platform`) is a self-hosted, multi-tenant enterprise Agentic AI and workflow platform.
Tagline: *From business requirements to intelligent execution.*

## Source of truth — read before implementing a feature

1. [REQUIREMENTS.md](REQUIREMENTS.md) — numbered requirements
2. [ARCHITECTURE.md](ARCHITECTURE.md) — boundaries, data ownership, technology responsibilities
3. [ROADMAP.md](ROADMAP.md) — phases and acceptance criteria
4. [TASKS.md](TASKS.md) — current status, next steps, known issues
5. Relevant ADRs in [docs/adr](docs/adr/README.md), plus [docs/api/conventions.md](docs/api/conventions.md)
   and [docs/security/identity-and-access.md](docs/security/identity-and-access.md)

The original product brief is `development.txt`; the persistent rules below come from `rules.txt`.

## Development rules

- Act as a senior engineer. Implement working functionality, not superficial demonstrations.
- Prefer maintainable solutions over unnecessary complexity; every dependency needs a documented purpose
  (ARCHITECTURE.md §8).
- Never hardcode secrets, fake test results, fake AI responses outside explicitly labeled demo/test modes,
  or hardcode dashboard metrics.
- Never mark unfinished features as complete or leave placeholders in completed functionality.
- Never bypass authentication, authorization, or tenant isolation. Never let agents execute unauthorized
  tools or perform external writes without the required approval.
- Never deploy billable cloud resources without explicit authorization. Never push to remote repositories or
  create commits without authorization.
- Preserve existing user modifications; do not overwrite work unnecessarily.
- English for all code, comments, documentation, API descriptions, and UI text. UI text is written in English and
  translated through `apps/dashboard/src/lib/i18n` (Turkish today, ADR-0045); every `t()` string needs a Turkish entry.

## Workflow

1. Inspect the repository and read TASKS.md.
2. Identify the next incomplete requirement and the relevant ADRs.
3. Implement the smallest complete vertical slice (backend behavior before the related frontend).
4. Run the relevant tests; fix failures and regressions before expanding scope.
5. Verify the phase acceptance criteria.
6. Update documentation, TASKS.md, ROADMAP.md, and CHANGELOG.md.
7. Report completed work, commands and tests executed with their actual results, and remaining limitations.

When approaching context limits: update TASKS.md with current status, unfinished work, decisions, and
outstanding errors so another session can continue. Never rely on conversation history as the only record.

## Architecture responsibilities (do not blur)

Django → control plane · FastAPI → AI execution and supporting APIs · LangGraph → agent orchestration ·
Flowable → business processes · LiteLLM → provider abstraction · MCP → tool/resource integration ·
Kafka → durable domain events · RabbitMQ + Celery → background jobs · PostgreSQL → source of truth ·
Redis → caching and temporary coordination · Qdrant → vectors · Elasticsearch → lexical retrieval ·
Neo4j → relationships · Langfuse → AI observability · LangSmith → optional · AgentCore → optional AWS.

## Repository layout

| Path | Contents |
|---|---|
| `apps/control-plane` | Django control plane (`nexus_control` package): `accounts`, `tenancy`, `iam`, `audit`, `common` |
| `apps/dashboard` | React + TypeScript SPA (Vite, Tailwind, shadcn/ui, TanStack Query, Zustand, React Router) |
| `packages/nexus-testing` | Shared pytest plugins (Testcontainers PostgreSQL) |
| `infrastructure/docker` | Edge image and NGINX configuration, PostgreSQL provisioning script |
| `docs/` | ADRs, architecture, API conventions and generated OpenAPI, security |
| `scripts/` | Developer scripts |

## Commands

| Task | Command |
|---|---|
| Create `.env` with generated secrets | `make env` |
| Install toolchains (uv + pnpm) | `make install` |
| Start the core stack (<http://localhost:8300>) | `make up` · stop: `make down` · logs: `make logs` |
| Backend lint / format / types | `make lint-backend` · `make format` · `make typecheck-backend` |
| Backend tests (real PostgreSQL via Testcontainers, or `NEXUS_DATABASE_URL`) | `make test-backend` |
| Frontend lint / types / unit tests / build | `make lint-frontend` · `make typecheck-frontend` · `make test-frontend` · `make build-frontend` |
| End-to-end tests against the running stack (workflows: `make up-enterprise` and `NEXUS_E2E_ENTERPRISE=1`) | `make test-e2e` |
| Regenerate README screenshots (running stack) | `NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots` |
| Record README GIFs (running stack, ffmpeg, LM Studio model via `NEXUS_GIF_LM_STUDIO_URL` / `_MODEL`) | `NEXUS_CAPTURE_GIFS=1 pnpm --dir apps/dashboard test:e2e readme-gifs && scripts/make-readme-gifs.sh` |
| Everything CI runs locally | `make check` |
| Export OpenAPI schema | `make openapi` |
| Security scans (Bandit, Trivy via Docker) | `make security` |
| Run Django locally against Compose databases | `make dev-api` (port 8301) · dashboard dev server: `make dev-web` (port 8305) |

## Conventions

**Python (3.13, uv workspace):** Ruff (lint + format) and mypy (strict for `nexus_control`) must pass.
Views stay thin; business rules and transactions live in `services.py`; read queries in `selectors.py`.
Every tenant query filters by organization (and workspace). State changes record audit events in the same
transaction. Errors are RFC 9457 problem details. Use `structlog` with bound context — never `print`.
UUIDv7 primary keys via `nexus_control.common.ids.uuid7`.

**TypeScript:** strict mode, ESLint + Prettier. Server state via TanStack Query; client state via Zustand.
Access tokens live only in memory. Every data view has loading, empty, and error states. Only implemented
modules appear in navigation.

**Testing:** pytest with real PostgreSQL; do not mock the behavior under test. Cross-tenant tests for every
tenant-scoped endpoint. Vitest + Testing Library for components; Playwright for end-to-end flows.

**Git:** no commits or pushes without explicit authorization.

## Ports (defaults, configurable in `.env`)

8300 edge (dashboard + API) · 8301 control plane · 8305 Vite dev server · 55432 PostgreSQL · 56379 Redis
(databases bind to `127.0.0.1`). Other projects on the development machine use 3000, 5173, 5432, 6379, 8000,
8800–8808, and 9090, so avoid them.
