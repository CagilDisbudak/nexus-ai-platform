"""Business rules for organizations, memberships, workspaces, and invitations."""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError

from nexus_control.accounts.models import User, normalize_email
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.crypto import keyed_hash
from nexus_control.common.exceptions import ConflictError, LastAdministratorError, ProblemError
from nexus_control.iam.authorization import user_permissions
from nexus_control.iam.catalog import ORG_ADMIN
from nexus_control.iam.models import APIKey, Role, RoleAssignment
from nexus_control.iam.services import (
    RoleGrant,
    count_other_org_admins,
    create_role_assignment,
    ensure_can_grant,
    get_assignable_role,
)
from nexus_control.tenancy.models import (
    Invitation,
    Organization,
    OrganizationMembership,
    Workspace,
)

DEFAULT_WORKSPACE_NAME = "Default"
DEFAULT_WORKSPACE_SLUG = "default"
_SLUG_MAX_LENGTH = 50


def _derive_slug(name: str) -> str:
    base = slugify(name)[:_SLUG_MAX_LENGTH].strip("-")
    return base or "org"


def _unique_organization_slug(name: str) -> str:
    base = _derive_slug(name)
    if not Organization.objects.filter(slug=base).exists():
        return base
    for _ in range(10):
        candidate = f"{base[: _SLUG_MAX_LENGTH - 5]}-{secrets.token_hex(2)}"
        if not Organization.objects.filter(slug=candidate).exists():
            return candidate
    raise ConflictError(
        "Could not derive a unique slug; provide one explicitly.", code="slug_taken"
    )


def create_organization(
    *, actor: Actor, user: User, name: str, slug: str | None = None
) -> Organization:
    """Create an organization with a default workspace; the creator becomes Organization Administrator."""
    final_slug = slug or _unique_organization_slug(name)
    admin_role = Role.objects.get(key=ORG_ADMIN, organization__isnull=True)
    try:
        with transaction.atomic():
            organization = Organization.objects.create(
                name=name.strip(), slug=final_slug, created_by=user
            )
            OrganizationMembership.objects.create(
                organization=organization, user=user, added_by=user
            )
            assignment = RoleAssignment.objects.create(
                scope_type=RoleAssignment.ScopeType.ORGANIZATION,
                organization=organization,
                role=admin_role,
                user=user,
                created_by=user,
            )
            workspace = Workspace.objects.create(
                organization=organization,
                name=DEFAULT_WORKSPACE_NAME,
                slug=DEFAULT_WORKSPACE_SLUG,
                description="Created automatically with the organization.",
                is_default=True,
                created_by=user,
            )
            record_event(
                action="organization.created",
                actor=actor,
                organization_id=organization.pk,
                resource_type="organization",
                resource_id=organization.pk,
                metadata={"name": organization.name, "slug": organization.slug},
            )
            record_event(
                action="role_assignment.created",
                actor=actor,
                organization_id=organization.pk,
                resource_type="role_assignment",
                resource_id=assignment.pk,
                metadata={
                    "user_id": user.pk,
                    "role": ORG_ADMIN,
                    "scope_type": assignment.scope_type,
                },
            )
            record_event(
                action="workspace.created",
                actor=actor,
                organization_id=organization.pk,
                workspace_id=workspace.pk,
                resource_type="workspace",
                resource_id=workspace.pk,
                metadata={"name": workspace.name, "slug": workspace.slug, "default": True},
            )
    except IntegrityError as exc:
        raise ConflictError(
            "An organization with this slug already exists.", code="slug_taken"
        ) from exc
    return organization


def update_organization(
    *, actor: Actor, organization: Organization, changes: dict[str, Any]
) -> Organization:
    applied = {
        field: value for field, value in changes.items() if getattr(organization, field) != value
    }
    if not applied:
        return organization
    with transaction.atomic():
        for field, value in applied.items():
            setattr(organization, field, value)
        organization.save(update_fields=[*applied.keys(), "updated_at"])
        record_event(
            action="organization.updated",
            actor=actor,
            organization_id=organization.pk,
            resource_type="organization",
            resource_id=organization.pk,
            metadata={"changed": applied},
        )
    return organization


def add_member(
    *,
    request: Any,
    actor: Actor,
    organization: Organization,
    email: str,
    grants: list[RoleGrant],
) -> OrganizationMembership:
    if not grants:
        raise ValidationError({"role_assignments": ["Assign at least one role."]})
    user = User.objects.filter(email=normalize_email(email), is_active=True).first()
    if user is None:
        raise ValidationError(
            {"email": ["No active account is registered with this email address."]}
        )
    # Validate every grant before writing anything (escalation guard included).
    for grant in grants:
        if grant.workspace is not None and grant.workspace.organization_id != organization.pk:
            raise ValidationError(
                {"role_assignments": ["A workspace does not belong to this organization."]}
            )
        ensure_can_grant(
            request,
            organization,
            get_assignable_role(organization, grant.role_key),
            grant.workspace,
        )

    try:
        with transaction.atomic():
            membership = OrganizationMembership.objects.create(
                organization=organization, user=user, added_by_id=actor.user_id
            )
            record_event(
                action="member.added",
                actor=actor,
                organization_id=organization.pk,
                resource_type="membership",
                resource_id=membership.pk,
                metadata={"user_id": user.pk, "email": user.email},
            )
            for grant in grants:
                create_role_assignment(
                    request=request, actor=actor, organization=organization, user=user, grant=grant
                )
    except IntegrityError as exc:
        raise ConflictError(
            "The user is already a member of this organization.", code="already_member"
        ) from exc
    return membership


def remove_member(
    *, actor: Actor, organization: Organization, membership: OrganizationMembership
) -> None:
    """Remove a member, their role assignments in the organization, and revoke their API keys there."""
    with transaction.atomic():
        Organization.objects.select_for_update().get(pk=organization.pk)
        holds_admin = RoleAssignment.objects.filter(
            organization=organization,
            user_id=membership.user_id,
            scope_type=RoleAssignment.ScopeType.ORGANIZATION,
            role__key=ORG_ADMIN,
            role__organization__isnull=True,
        ).exists()
        if (
            holds_admin
            and count_other_org_admins(organization, excluding_user_id=membership.user_id) == 0
        ):
            raise LastAdministratorError()
        removed_assignments, _ = RoleAssignment.objects.filter(
            organization=organization, user_id=membership.user_id
        ).delete()
        revoked_keys = APIKey.objects.filter(
            organization=organization, owner_id=membership.user_id, revoked_at__isnull=True
        ).update(revoked_at=timezone.now(), revoked_by_id=actor.user_id)
        record_event(
            action="member.removed",
            actor=actor,
            organization_id=organization.pk,
            resource_type="membership",
            resource_id=membership.pk,
            metadata={
                "user_id": membership.user_id,
                "removed_role_assignments": removed_assignments,
                "revoked_api_keys": revoked_keys,
                "self_removal": actor.user_id == membership.user_id,
            },
        )
        membership.delete()


def create_workspace(
    *,
    actor: Actor,
    user: User | None,
    organization: Organization,
    name: str,
    slug: str | None,
    description: str,
    data_classification: str,
) -> Workspace:
    final_slug = slug or (slugify(name)[:_SLUG_MAX_LENGTH].strip("-") or "workspace")
    try:
        with transaction.atomic():
            workspace = Workspace.objects.create(
                organization=organization,
                name=name.strip(),
                slug=final_slug,
                description=description.strip(),
                data_classification=data_classification,
                created_by=user,
            )
            record_event(
                action="workspace.created",
                actor=actor,
                organization_id=organization.pk,
                workspace_id=workspace.pk,
                resource_type="workspace",
                resource_id=workspace.pk,
                metadata={
                    "name": workspace.name,
                    "slug": workspace.slug,
                    "data_classification": workspace.data_classification,
                },
            )
    except IntegrityError as exc:
        raise ConflictError(
            "A workspace with this slug already exists in the organization.", code="slug_taken"
        ) from exc
    return workspace


def update_workspace(*, actor: Actor, workspace: Workspace, changes: dict[str, Any]) -> Workspace:
    applied = {
        field: value for field, value in changes.items() if getattr(workspace, field) != value
    }
    if not applied:
        return workspace
    try:
        with transaction.atomic():
            previous = {field: getattr(workspace, field) for field in applied}
            for field, value in applied.items():
                setattr(workspace, field, value)
            workspace.save(update_fields=[*applied.keys(), "updated_at"])
            record_event(
                action="workspace.updated",
                actor=actor,
                organization_id=workspace.organization_id,
                workspace_id=workspace.pk,
                resource_type="workspace",
                resource_id=workspace.pk,
                metadata={"changed": applied, "previous": previous},
            )
    except IntegrityError as exc:
        raise ConflictError(
            "A workspace with this slug already exists in the organization.", code="slug_taken"
        ) from exc
    return workspace


# ---------------------------------------------------------------------------------------------
# Invitations (IAM-016)
# ---------------------------------------------------------------------------------------------

INVITATION_TTL = timedelta(days=7)
INVITATION_TOKEN_PREFIX = "nxi_"  # noqa: S105 # nosec B105 - a public marker, not a credential
_INVITATION_TOKEN_PATTERN = re.compile(r"^nxi_[A-Za-z0-9_\-]{43}$")
_INVITATION_HASH_PURPOSE = "nexus.invitations.v1"


class InvitationEmailMismatchError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This invitation was sent to a different email address."
    default_code = "invitation_email_mismatch"
    title = "Permission denied"


@dataclass(frozen=True, slots=True)
class CreatedInvitation:
    invitation: Invitation
    token: str


def hash_invitation_token(token: str) -> str:
    return keyed_hash(_INVITATION_HASH_PURPOSE, token.encode())


def invitation_by_token(token: str) -> Invitation | None:
    """The invitation for a link token, or ``None``; only the keyed hash is ever compared."""
    if not _INVITATION_TOKEN_PATTERN.match(token):
        return None
    return (
        Invitation.objects.select_related("organization")
        .filter(token_hash=hash_invitation_token(token))
        .first()
    )


def _validate_grants(
    request: Any, organization: Organization, grants: list[RoleGrant]
) -> list[Role]:
    """Every grant must be assignable here and within the granter's own permissions (no escalation)."""
    roles: list[Role] = []
    for grant in grants:
        if grant.workspace is not None and grant.workspace.organization_id != organization.pk:
            raise ValidationError(
                {"role_assignments": ["A workspace does not belong to this organization."]}
            )
        role = get_assignable_role(organization, grant.role_key)
        ensure_can_grant(request, organization, role, grant.workspace)
        roles.append(role)
    return roles


def create_invitation(
    *,
    request: Any,
    actor: Actor,
    organization: Organization,
    inviter: User,
    email: str,
    grants: list[RoleGrant],
) -> CreatedInvitation:
    """Create an invitation link. The outcome never depends on whether the email has an account."""
    if not grants:
        raise ValidationError({"role_assignments": ["Assign at least one role."]})
    _validate_grants(request, organization, grants)
    token = INVITATION_TOKEN_PREFIX + secrets.token_urlsafe(32)
    stored_grants = [
        {
            "role": grant.role_key,
            "workspace_id": str(grant.workspace.pk) if grant.workspace else None,
        }
        for grant in grants
    ]
    with transaction.atomic():
        invitation = Invitation.objects.create(
            organization=organization,
            email=normalize_email(email),
            role_assignments=stored_grants,
            token_hash=hash_invitation_token(token),
            created_by=inviter,
            expires_at=timezone.now() + INVITATION_TTL,
        )
        record_event(
            action="invitation.created",
            actor=actor,
            organization_id=organization.pk,
            resource_type="invitation",
            resource_id=invitation.pk,
            metadata={
                "email": invitation.email,
                "role_assignments": stored_grants,
                "expires_at": invitation.expires_at,
            },
        )
    return CreatedInvitation(invitation=invitation, token=token)


def revoke_invitation(*, actor: Actor, invitation: Invitation) -> Invitation:
    with transaction.atomic():
        locked = Invitation.objects.select_for_update().get(pk=invitation.pk)
        if locked.accepted_at is not None:
            raise ConflictError(
                "The invitation was already accepted.", code="invitation_already_accepted"
            )
        if locked.revoked_at is not None:
            return locked
        locked.revoked_at = timezone.now()
        locked.save(update_fields=["revoked_at"])
        record_event(
            action="invitation.revoked",
            actor=actor,
            organization_id=locked.organization_id,
            resource_type="invitation",
            resource_id=locked.pk,
            metadata={"email": locked.email},
        )
    return locked


def ensure_invitation_usable(invitation: Invitation, email: str) -> None:
    """Raise unless ``invitation`` can still be accepted by the account with ``email``."""
    current = invitation.status
    if current == Invitation.Status.ACCEPTED:
        raise ConflictError(
            "The invitation was already accepted.", code="invitation_already_accepted"
        )
    if current == Invitation.Status.REVOKED or (
        invitation.organization.status != Organization.Status.ACTIVE
    ):
        raise ConflictError("The invitation was revoked.", code="invitation_revoked")
    if current == Invitation.Status.EXPIRED:
        raise ConflictError("The invitation has expired.", code="invitation_expired")
    if normalize_email(email) != invitation.email:
        raise InvitationEmailMismatchError()


def _invitation_grants(invitation: Invitation) -> list[RoleGrant]:
    grants: list[RoleGrant] = []
    for item in invitation.role_assignments:
        workspace = None
        if item.get("workspace_id"):
            workspace = Workspace.objects.filter(
                pk=uuid.UUID(str(item["workspace_id"])), organization_id=invitation.organization_id
            ).first()
            if workspace is None:
                raise _invitation_no_longer_valid()
        grants.append(RoleGrant(role_key=str(item["role"]), workspace=workspace))
    return grants


def _invitation_no_longer_valid() -> ConflictError:
    return ConflictError(
        "The invitation is no longer valid; ask an administrator for a new one.",
        code="invitation_invalid",
    )


def accept_invitation(*, invitation_id: uuid.UUID, user: User) -> OrganizationMembership:
    """Join the organization with the invited roles (single use, row-locked).

    The grants are re-validated against the inviter's current permissions, so an invitation stops working
    when its creator can no longer manage members or grant those roles.
    """
    actor = Actor.for_user(user)
    with transaction.atomic():
        invitation = (
            Invitation.objects.select_for_update(of=("self",))
            .select_related("organization", "created_by")
            .get(pk=invitation_id)
        )
        ensure_invitation_usable(invitation, user.email)
        organization = invitation.organization
        if OrganizationMembership.objects.filter(organization=organization, user=user).exists():
            raise ConflictError(
                "You are already a member of this organization.", code="already_member"
            )
        inviter = invitation.created_by
        inviter_permissions = (
            user_permissions(inviter.pk, organization.pk) if inviter and inviter.is_active else None
        )
        if inviter is None or "member:manage" not in (inviter_permissions or frozenset()):
            raise _invitation_no_longer_valid()
        grants = _invitation_grants(invitation)
        try:
            roles = _validate_grants(SimpleNamespace(user=inviter, auth=None), organization, grants)
        except (PermissionDenied, ValidationError) as exc:
            raise _invitation_no_longer_valid() from exc

        membership = OrganizationMembership.objects.create(
            organization=organization, user=user, added_by=inviter
        )
        invitation.accepted_at = timezone.now()
        invitation.accepted_by = user
        invitation.save(update_fields=["accepted_at", "accepted_by"])
        record_event(
            action="invitation.accepted",
            actor=actor,
            organization_id=organization.pk,
            resource_type="invitation",
            resource_id=invitation.pk,
            metadata={"user_id": user.pk, "invited_by": inviter.pk},
        )
        record_event(
            action="member.added",
            actor=actor,
            organization_id=organization.pk,
            resource_type="membership",
            resource_id=membership.pk,
            metadata={
                "user_id": user.pk,
                "email": user.email,
                "invitation_id": invitation.pk,
                "invited_by": inviter.pk,
            },
        )
        for grant, role in zip(grants, roles, strict=True):
            assignment = RoleAssignment.objects.create(
                scope_type=RoleAssignment.ScopeType.WORKSPACE
                if grant.workspace
                else RoleAssignment.ScopeType.ORGANIZATION,
                organization=organization,
                workspace=grant.workspace,
                role=role,
                user=user,
                created_by=inviter,
            )
            record_event(
                action="role_assignment.created",
                actor=actor,
                organization_id=organization.pk,
                workspace_id=assignment.workspace_id,
                resource_type="role_assignment",
                resource_id=assignment.pk,
                metadata={
                    "user_id": user.pk,
                    "role": role.key,
                    "scope_type": assignment.scope_type,
                    "invitation_id": invitation.pk,
                    "granted_by": inviter.pk,
                },
            )
    return membership
