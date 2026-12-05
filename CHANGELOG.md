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

### Security
- API keys can no longer remove their owner from an organization through the self-removal path.
- Container images apply OS security updates at build time; the control-plane runtime image no longer
  contains pip; base images updated to `python:3.13.18-slim-trixie`, `node:26.14.0-alpine`, and
  `nginxinc/nginx-unprivileged:1.31.7-alpine`. Trivy reports no fixable HIGH/CRITICAL vulnerabilities in
  the lockfiles, Dockerfiles, or the three images.
- The edge is the single source of `X-Content-Type-Options`, `Referrer-Policy`, and `X-Frame-Options`
  (duplicate upstream copies are hidden).
