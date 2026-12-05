"""Business rules for role assignments and API keys."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.exceptions import ConflictError, LastAdministratorError
from nexus_control.config import get_settings
from nexus_control.iam.api_keys import generate_key
from nexus_control.iam.authorization import resolve_permissions, user_permissions
from nexus_control.iam.catalog import (
    ORG_ADMIN,
    PERMISSIONS_BY_CODE,
    ScopeLevel,
    permissions_applicable_at,
)
from nexus_control.iam.models import APIKey, Role, RoleAssignment
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace


@dataclass(frozen=True, slots=True)
class RoleGrant:
    role_key: str
    workspace: Workspace | None = None


def get_assignable_role(organization: Organization, role_key: str) -> Role:
    role = (
        Role.objects.filter(key=role_key, scope_level=ScopeLevel.ORGANIZATION.value)
        .filter(organization__isnull=True)
        .prefetch_related("permissions")
        .first()
    ) or (
        Role.objects.filter(key=role_key, organization=organization)
        .prefetch_related("permissions")
        .first()
    )
    if role is None:
        raise ValidationError({"role": [f"Unknown or non-assignable role: {role_key}."]})
    return role


def _role_permissions_at(role: Role, workspace: Workspace | None) -> frozenset[str]:
    codes = frozenset(permission.code for permission in role.permissions.all())
    level = ScopeLevel.WORKSPACE if workspace is not None else ScopeLevel.ORGANIZATION
    return permissions_applicable_at(codes, level)


def ensure_can_grant(
    request: Any, organization: Organization, role: Role, workspace: Workspace | None
) -> None:
    """Escalation guard: the actor must hold every permission the grant confers at its scope."""
    held = (
        resolve_permissions(request, organization.pk, workspace.pk if workspace else None)
        or frozenset()
    )
    missing = _role_permissions_at(role, workspace) - held
    if missing:
        raise PermissionDenied(
            f"You cannot grant or revoke the role '{role.key}' because you lack: {', '.join(sorted(missing))}."
        )


def _validate_workspace(organization: Organization, workspace: Workspace | None) -> None:
    if workspace is not None and workspace.organization_id != organization.pk:
        raise ValidationError(
            {"workspace_id": ["The workspace does not belong to this organization."]}
        )


def _audit_assignment(action: str, actor: Actor, assignment: RoleAssignment) -> None:
    record_event(
        action=action,
        actor=actor,
        organization_id=assignment.organization_id,
        workspace_id=assignment.workspace_id,
        resource_type="role_assignment",
        resource_id=assignment.pk,
        metadata={
            "user_id": assignment.user_id,
            "role": assignment.role.key,
            "scope_type": assignment.scope_type,
        },
    )


def create_role_assignment(
    *,
    request: Any,
    actor: Actor,
    organization: Organization,
    user: User,
    grant: RoleGrant,
) -> RoleAssignment:
    _validate_workspace(organization, grant.workspace)
    if not OrganizationMembership.objects.filter(
        organization=organization, user=user, status=OrganizationMembership.Status.ACTIVE
    ).exists():
        raise ValidationError(
            {"user_id": ["The user is not an active member of this organization."]}
        )
    role = get_assignable_role(organization, grant.role_key)
    ensure_can_grant(request, organization, role, grant.workspace)
    scope_type = (
        RoleAssignment.ScopeType.WORKSPACE
        if grant.workspace
        else RoleAssignment.ScopeType.ORGANIZATION
    )
    try:
        with transaction.atomic():
            assignment = RoleAssignment.objects.create(
                scope_type=scope_type,
                organization=organization,
                workspace=grant.workspace,
                role=role,
                user=user,
                created_by_id=actor.user_id,
            )
            _audit_assignment("role_assignment.created", actor, assignment)
    except IntegrityError as exc:
        raise ConflictError(
            "The user already has this role at this scope.", code="duplicate_assignment"
        ) from exc
    return assignment


def count_other_org_admins(organization: Organization, *, excluding_user_id: uuid.UUID) -> int:
    return (
        RoleAssignment.objects.filter(
            organization=organization,
            scope_type=RoleAssignment.ScopeType.ORGANIZATION,
            role__key=ORG_ADMIN,
            role__organization__isnull=True,
            user__memberships__organization=organization,
            user__memberships__status=OrganizationMembership.Status.ACTIVE,
            user__is_active=True,
        )
        .exclude(user_id=excluding_user_id)
        .values("user_id")
        .distinct()
        .count()
    )


def is_org_admin_assignment(assignment: RoleAssignment) -> bool:
    return (
        assignment.scope_type == RoleAssignment.ScopeType.ORGANIZATION
        and assignment.role.key == ORG_ADMIN
        and assignment.role.organization_id is None
    )


def delete_role_assignment(
    *, request: Any, actor: Actor, organization: Organization, assignment: RoleAssignment
) -> None:
    ensure_can_grant(request, organization, assignment.role, assignment.workspace)
    with transaction.atomic():
        # Serialize administrator changes per organization so concurrent removals cannot drop the last one.
        Organization.objects.select_for_update().get(pk=organization.pk)
        if is_org_admin_assignment(assignment) and (
            count_other_org_admins(organization, excluding_user_id=assignment.user_id) == 0
        ):
            raise LastAdministratorError()
        _audit_assignment("role_assignment.deleted", actor, assignment)
        assignment.delete()


# ---------------------------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CreatedAPIKey:
    api_key: APIKey
    token: str


def create_api_key(
    *,
    actor: Actor,
    organization: Organization,
    owner: User,
    name: str,
    scopes: list[str],
    workspace: Workspace | None,
    expires_in_days: int | None,
) -> CreatedAPIKey:
    config = get_settings()
    _validate_workspace(organization, workspace)
    unique_scopes = sorted(set(scopes))
    if not unique_scopes:
        raise ValidationError({"scopes": ["Select at least one scope."]})
    errors: list[str] = []
    for code in unique_scopes:
        definition = PERMISSIONS_BY_CODE.get(code)
        if definition is None:
            errors.append(f"Unknown permission: {code}.")
        elif not definition.grantable_to_api_keys or definition.scope_level is ScopeLevel.PLATFORM:
            errors.append(f"Permission {code} cannot be granted to API keys.")
        elif workspace is not None and definition.scope_level is not ScopeLevel.WORKSPACE:
            errors.append(
                f"Workspace-restricted keys only accept workspace permissions; {code} is not one."
            )
    if errors:
        raise ValidationError({"scopes": errors})

    held = (
        user_permissions(owner.pk, organization.pk, workspace.pk if workspace else None)
        or frozenset()
    )
    missing = set(unique_scopes) - held
    if missing:
        raise PermissionDenied(
            f"You cannot grant scopes you do not hold: {', '.join(sorted(missing))}."
        )

    days = expires_in_days if expires_in_days is not None else config.api_key_default_ttl_days
    if not 1 <= days <= config.api_key_max_ttl_days:
        raise ValidationError(
            {"expires_in_days": [f"Must be between 1 and {config.api_key_max_ttl_days} days."]}
        )
    generated = generate_key()
    with transaction.atomic():
        api_key = APIKey.objects.create(
            organization=organization,
            workspace=workspace,
            owner=owner,
            name=name.strip(),
            prefix=generated.prefix,
            secret_hash=generated.secret_hash,
            scopes=unique_scopes,
            expires_at=timezone.now() + timedelta(days=days),
        )
        record_event(
            action="api_key.created",
            actor=actor,
            organization_id=organization.pk,
            workspace_id=workspace.pk if workspace else None,
            resource_type="api_key",
            resource_id=api_key.pk,
            metadata={
                "name": api_key.name,
                "prefix": api_key.prefix,
                "scopes": unique_scopes,
                "expires_at": api_key.expires_at,
            },
        )
    return CreatedAPIKey(api_key=api_key, token=generated.token)


def revoke_api_key(*, actor: Actor, api_key: APIKey, reason: str = "revoked") -> APIKey:
    if api_key.revoked_at is not None:
        return api_key
    with transaction.atomic():
        locked = APIKey.objects.select_for_update().get(pk=api_key.pk)
        if locked.revoked_at is not None:
            return locked
        locked.revoked_at = timezone.now()
        locked.revoked_by_id = actor.user_id
        locked.save(update_fields=["revoked_at", "revoked_by"])
        record_event(
            action="api_key.revoked",
            actor=actor,
            organization_id=locked.organization_id,
            workspace_id=locked.workspace_id,
            resource_type="api_key",
            resource_id=locked.pk,
            metadata={"prefix": locked.prefix, "reason": reason},
        )
    return locked
