# Contributing to NexusAI

Thank you for your interest in NexusAI. This guide explains how to set up a development environment and
what a contribution needs before it can be merged.

## Ground rules

- Read [REQUIREMENTS.md](REQUIREMENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), the relevant
  [ADRs](docs/adr/README.md), and [TASKS.md](TASKS.md) before starting larger changes. Significant design
  changes need a new or superseding ADR.
- Keep each technology within its documented responsibility (ARCHITECTURE.md §8).
- Never weaken authentication, authorization, tenant isolation, or audit guarantees. Every tenant-scoped
  endpoint needs a cross-tenant test.
- Report real results. Do not add placeholder implementations, fake data in the UI, or unverified claims to
  the documentation.
- Security issues: follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Prerequisites

| Tool | Version | Purpose |
|---|---|---|
| Docker + Docker Compose | Docker 27+ / Compose v2.30+ | Local environment and Testcontainers |
| uv | 0.13+ | Python toolchain (installs Python 3.13 automatically) |
| Node.js + pnpm | Node 26 LTS, pnpm 10 | Dashboard |

## Setup

```sh
make env        # .env with generated secrets
make install    # uv sync + pnpm install from lockfiles
make up         # core environment at http://localhost:8300
uv run pre-commit install
```

For faster backend iteration, `make dev-api` runs Django on the host (port 8301) against the Compose
databases, and `make dev-web` runs the Vite dev server (port 8305).

## Before opening a pull request

```sh
make check      # lint, type checks, backend + frontend tests, build, OpenAPI drift check
make test-e2e   # Playwright against the running stack (after `make up`)
make security   # Bandit and Trivy
```

- Backend tests run against real PostgreSQL. Without `NEXUS_DATABASE_URL`, the shared pytest plugin starts a
  disposable PostgreSQL container automatically.
- If you change API behavior, run `make openapi` and commit the updated schema in
  `docs/api/openapi/control-plane.yaml`.
- Update documentation, `TASKS.md`, and `CHANGELOG.md` (under *Unreleased*) with your change.

## Code style

- **Python:** Ruff formatting and linting, mypy in strict mode. Thin views; business rules and transactions
  in `services.py`; read queries in `selectors.py`; audit events recorded in the same transaction as the
  state change.
- **TypeScript:** strict TypeScript, ESLint, Prettier. Server state with TanStack Query, client state with
  Zustand; access tokens stay in memory.
- **Commits:** small, focused commits with descriptive messages (for example `feat(iam): …`,
  `fix(auth): …`, `docs: …`).

## License

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
