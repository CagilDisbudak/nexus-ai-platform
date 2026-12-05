"""Business rules for organizations, memberships, and workspaces."""

from __future__ import annotations

import secrets
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from nexus_control.accounts.models import User, normalize_email
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.exceptions import ConflictError, LastAdministratorError
from nexus_control.iam.catalog import ORG_ADMIN
from nexus_control.iam.models import APIKey, Role, RoleAssignment
from nexus_control.iam.services import (
    RoleGrant,
    count_other_org_admins,
    create_role_assignment,
    ensure_can_grant,
    get_assignable_role,
)
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace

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
    user: User,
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
