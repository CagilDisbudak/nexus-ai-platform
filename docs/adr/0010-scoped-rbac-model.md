# ADR-0010: Scoped role-based access control

- Status: Accepted
- Date: 2026-12-05

## Context

The brief defines eight roles and granular permissions, and requires every resource to be scoped to an
organization and workspace. Administrators need organization-wide roles (auditors, security reviewers),
while developers may only work in specific workspaces.

## Decision

- **Permission:** a stable `resource:action` code with a scope level: `platform`, `organization`, or
  `workspace`. The catalog is defined in code and synchronized to the database after migrations.
- **Role:** a named set of permissions. System roles (Platform Administrator, Organization Administrator,
  Developer, AI Engineer, Operator, Security Reviewer, Auditor, Viewer) are defined in code and immutable
  through the API. The model supports organization-defined custom roles later.
- **RoleAssignment:** `(principal, role, scope)` where scope is the platform, one organization, or one
  workspace. Database constraints enforce scope consistency and uniqueness.
- **Evaluation:** for an organization-level action, only organization-scoped assignments count. For a
  workspace-level action in workspace *W*, organization-scoped assignments and assignments on *W* count.
  Effective permissions are the union of the assigned roles' permissions. Membership in the organization is
  required for any assignment to apply.
- **Escalation prevention:** a principal may grant a role only if it holds every permission in that role at
  the target scope; API key scopes must be a subset of the creator's permissions.
- **Last administrator protection:** removing the final organization-scoped Organization Administrator is
  rejected; concurrent changes serialize on the organization row (`SELECT … FOR UPDATE`).
- **Platform Administrator** holds platform permissions only and has no implicit access to tenant data.

## Alternatives

- **One role per membership:** simpler, but cannot express workspace-specific access or combined duties.
- **Relationship-based access control (Zanzibar-style):** more expressive, but heavier than the current
  requirements; the assignment model can evolve toward it.
- **Django's built-in permissions/groups:** global, not tenant-scoped.

## Consequences

- Clear answers to "who can do what where" via one table, easy to audit and to test.

## Trade-offs

- Permission union across scopes means an organization-wide role grants access to all workspaces; the UI
  makes scope explicit when assigning roles.

## Current implementation status

Implemented in Phase 1 (`nexus_control.iam`). The permission catalog grows with each phase.
