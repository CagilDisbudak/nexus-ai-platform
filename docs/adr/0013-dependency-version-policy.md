# ADR-0013: Dependency version policy

- Status: Accepted
- Date: 2026-12-05

## Context

The brief requires mutually compatible, pinned dependency versions based on official documentation, with
reproducible lockfiles. In December 2026 several ecosystems had fresh major releases (Django 6.1,
TypeScript 7, PostgreSQL 19) whose surrounding libraries had not yet declared support.

## Decision

1. Prefer the newest version that **every dependent library officially supports**, and long-term-support
   releases for foundational frameworks.
2. Pin exact versions in `pyproject.toml` for direct dependencies, lock transitive dependencies in
   `uv.lock` and `pnpm-lock.yaml`, and pin container base images to explicit versions.
3. Record compatibility exceptions here and in [ARCHITECTURE.md §15](../../ARCHITECTURE.md#15-technology-baseline-verified-december-2026).
4. Re-verify versions at the start of each phase before adding dependencies.

**Exceptions recorded in Phase 0:**

| Choice | Instead of | Reason |
|---|---|---|
| Django 5.2.20 LTS | Django 6.1.4 | drf-spectacular 0.30, django-cors-headers 4.9, pytest-django 4.14, django-redis 7.0 declare support up to 6.0 only; 5.2 LTS receives security fixes until April 2028 |
| mypy 1.19.x | mypy 2.4 | django-stubs 5.2.9 (matching Django 5.2) supports `mypy<1.20` |
| TypeScript 6.0.3 | TypeScript 7.0 (native port) | typescript-eslint 8.74 peer range is `<6.1.0` |
| PostgreSQL 18.7 | PostgreSQL 19.0 | 19.0 was newly released; 18.x is mature and supported by Django 5.2 |

**Exceptions recorded at the end of Phase 1 (image scanning):**

| Choice | Instead of | Reason |
|---|---|---|
| NGINX 1.31.7 mainline | NGINX 1.30.6 stable | The 1.30.6 image contains NGINX CVEs (including critical ones) fixed in 1.30.7, for which no unprivileged image was published; NGINX.org itself recommends mainline for most deployments |
| `apt-get upgrade` / `apk upgrade` at build time | Base packages as shipped | Base images lag behind distribution security updates; builds stay pinned to explicit base tags while picking up fixed OS packages |
| No `pip` in the control-plane runtime image | Keeping the base image's pip | The runtime never installs packages, and pip vendors libraries (urllib3, msgpack) with known vulnerabilities |

Lesson: Docker Hub tag listings must be sorted by version, not alphabetically, when checking for the latest
patch release (Phase 0 initially selected `python:3.13.13` although `3.13.18` existed).

## Alternatives

- **Always latest:** risks undeclared incompatibilities in security-relevant libraries.
- **Ranges without lockfiles:** non-reproducible builds.

## Consequences

- Upgrades are deliberate (Dependabot/Renovate PRs with CI), and the Django 6.2 LTS upgrade is planned for
  2027 once the ecosystem certifies it.

## Trade-offs

- Slightly older framework features (for example Django 6.x's built-in CSP middleware) in exchange for
  ecosystem compatibility; CSP for the SPA is served by NGINX instead.

## Current implementation status

Applied to Phase 1 lockfiles and images; the three Phase 1 images have no fixable HIGH or CRITICAL
vulnerabilities according to Trivy 0.77 (2026-12-05).
