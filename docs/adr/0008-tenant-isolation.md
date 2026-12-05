# ADR-0008: Tenant isolation enforcement

- Status: Accepted
- Date: 2026-12-05

## Context

NexusAI is multi-tenant: organizations contain workspaces, and workspaces contain agents, knowledge bases,
executions, credentials, and memory. A leak between organizations is the most severe failure the platform
can have. Isolation must hold in PostgreSQL and in every derived store, cache, background task, and model
prompt.

## Decision

1. **Ownership columns.** Every tenant-owned table has a non-null `organization_id`; workspace resources
   also have `workspace_id`. Composite indexes start with these columns.
2. **Resolution before access.** Every request resolves the target organization/workspace (from the URL or
   from the resource row) and computes the principal's effective permissions before any tenant data is
   read. Querysets in views are always filtered by the resolved tenant.
3. **Non-disclosure.** Principals who are not members of the owning organization receive `404`, never `403`.
4. **Derived stores carry tenant keys.** Qdrant payload filters, Elasticsearch filters, Neo4j properties,
   object-storage prefixes, Redis key prefixes, Celery task arguments, and LangGraph thread IDs include the
   organization (and workspace) ID, and the services that own them apply the filter server-side — never the
   client or the model.
5. **Credentials and prompts.** Credentials are resolved by the integration service at call time for the
   workspace being executed; agents never receive raw credentials or other tenants' context.
6. **Tests.** Every tenant-scoped endpoint has an automated cross-tenant test using two organizations
   (TEST-004, DEMO-007).

## Alternatives

- **Database per tenant:** strongest isolation, but heavy operational cost for many small tenants; may be
  offered later for dedicated deployments.
- **PostgreSQL row-level security as the primary mechanism:** strong defense in depth, but requires every
  code path (including background jobs) to set a session variable and complicates cross-tenant platform
  operations. Planned as an additional layer in Phase 11.
- **Frontend filtering:** explicitly forbidden.

## Consequences

- Isolation is explicit in code review: a query without a tenant filter is a defect.
- Cross-tenant tests grow with every new resource type.

## Trade-offs

- Application-level enforcement depends on discipline; mitigated by shared base classes, tests, and later
  RLS.

## Current implementation status

Implemented for Phase 1 resources (organizations, memberships, workspaces, role assignments, API keys,
audit events) with cross-tenant API tests. Derived-store enforcement is implemented with each store.
