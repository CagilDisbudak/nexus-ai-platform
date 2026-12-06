# ADR-0029: Service accounts and invitation links

- Status: Accepted
- Date: 2026-12-06

## Context

Automation (CI pipelines, scheduled jobs, integrations) needs non-human principals with their own roles and
keys, instead of borrowing a person's API key (IAM-015). Administrators also need to add people without learning
whether an email address is registered (IAM-016). Adding a member by email reveals exactly that.

## Decision

**Service accounts.**

- A `ServiceAccount` belongs to one organization and has a name, unique per organization regardless of case,
  a description, and an optional disabled time.
- Role assignments and API keys are owned by either a user or a service account, exactly one of the two.
  Database check constraints enforce this.
- A service-account API key authenticates as the service account:
  - Effective permissions are its role assignments intersected with the key's scopes.
  - A disabled account cannot authenticate.
  - It receives the baseline `organization:read` and `role:read` in its organization, like members.
- In `/internal/v1/authorize`, the principal carries `principal_type: "service_account"`; its `user_id` is the
  service account ID, its email is `null`, and it has a label. Services record it as actor type
  `service_account`.
- Service accounts are never members. They cannot decide approvals. Their organization administrator roles do
  not count toward the last-administrator rule.
- Delegations work for their keys, so automation can run agents within the account's permissions.
- Management needs `service_account:manage`, which is not grantable to API keys. Assigning roles follows the same
  no-escalation rule as for people. Key scopes must be held by both the account and the creator.

**Invitations.**

- An `Invitation` records the organization, the normalized email, role assignments (validated like adding a
  member), a keyed hash of the token, the creator, an expiry (7 days), and the acceptance or revocation.
- Creating an invitation (`member:manage`) returns the same response whether or not the email is registered or
  already a member. The link token is shown once.
- The public preview (`GET /api/v1/invitations/{token}`) reveals only the organization name, a masked email, the
  expiry, and the status.
- Accepting requires a signed-in person whose email matches. It is single-use. At acceptance, the inviter must
  still hold `member:manage` and the invited roles' permissions.
- Registration accepts `invitation_token`:
  - In `invite_only` mode it is required.
  - In `open` mode it is optional and auto-accepts.
  - In `disabled` mode nobody can register.
- Creations, revocations, and acceptances are audited.

## Alternatives

- **Service accounts as special users:** simpler joins, but they would gain login, sessions, and membership
  semantics they must not have.
- **Emailing invitation links:** needs the notification service (planned). The link is shown to the
  administrator to share instead.
- **Keeping add-by-email as the only path:** keeps the enumeration leak.

## Consequences

- Automation has auditable identities that can be disabled without touching anyone's personal keys.
- Organizations can run in `invite_only` mode without disclosing who is registered.

## Trade-offs

- Adding a member directly by email still exists for convenience and still reveals registration. Invitations
  are the recommended path.
- Invitation tokens are bearer secrets until accepted or revoked. They are stored hashed and expire after
  7 days.

## Current implementation status

Implemented in Phase 5:

- Code: `nexus_control/iam` (service accounts, authentication, authorization) and `nexus_control/tenancy`
  (invitations). Migrations `iam/0002_service_accounts`, `tenancy/0002_invitation`, and
  `audit/0003_service_actor_types`.
- Tests: `test_service_accounts.py`, `test_invitations.py`, plus cross-tenant checks in `test_isolation.py`.
