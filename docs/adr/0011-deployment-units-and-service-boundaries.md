# ADR-0011: Deployment units and evolving service boundaries

- Status: Accepted
- Date: 2026-12-05

## Context

The brief describes seven logical planes and suggests more than a dozen services, but also asks to
prioritize a working vertical slice and to avoid premature microservice fragmentation and empty services.

## Decision

- Start with **few deployment units, each a modular codebase with explicit internal boundaries**:
  `control-plane` (P1), `llm-gateway` (P2), `knowledge-engine` + worker (P3), `agent-engine` (P4),
  `mcp-hub` (P5), `sandbox-runner` (P6), `workflow-bridge` (P8).
- A new deployment unit is justified by at least one of: a different runtime or scaling profile, a security
  boundary (credentials, sandboxing), independent data ownership, or a different failure domain.
- Modules communicate through explicit interfaces (service functions in-process, HTTP/events across units).
  Splitting a module into a unit later must not change its public contract.
- An **edge** NGINX provides one origin for the dashboard and APIs, using path-based routing to the owning
  unit — the same shape as a Kubernetes Ingress.
- Directories exist only when they contain working code.

## Alternatives

- **One process for everything:** fastest start, but mixes Django CRUD with long-lived async AI work and
  shares failure domains with sandbox execution.
- **Many fine-grained services from day one:** high operational cost, distributed transactions everywhere,
  and empty services.

## Consequences

- Each unit owns its database (ADR-0007) and can scale independently.
- The edge keeps browser traffic same-origin, simplifying cookies, CORS, and CSP.

## Trade-offs

- Some modules (for example code intelligence) may live in the knowledge engine initially and move out
  later; the boundary is kept explicit to make that cheap.

## Current implementation status

Phase 1 implements `edge`, `dashboard`, `control-plane`, `postgres`, and `redis`.
