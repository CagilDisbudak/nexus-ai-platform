"""Business rules for role assignments, service accounts, and API keys."""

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
from nexus_control.iam.authorization import (
    resolve_permissions,
    service_account_permissions,
    user_permissions,
)
from nexus_control.iam.catalog import (
    ORG_ADMIN,
    PERMISSIONS_BY_CODE,
    ScopeLevel,
    permissions_applicable_at,
)
from nexus_control.iam.models import APIKey, Role, RoleAssignment, ServiceAccount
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
    principal: dict[str, Any] = (
        {"service_account_id": assignment.service_account_id}
        if assignment.service_account_id is not None
        else {"user_id": assignment.user_id}
    )
    record_event(
        action=action,
        actor=actor,
        organization_id=assignment.organization_id,
        workspace_id=assignment.workspace_id,
        resource_type="role_assignment",
        resource_id=assignment.pk,
        metadata={
            **principal,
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
        if (
            assignment.user_id is not None
            and is_org_admin_assignment(assignment)
            and count_other_org_admins(organization, excluding_user_id=assignment.user_id) == 0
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


def _validated_scopes(scopes: list[str], workspace: Workspace | None) -> list[str]:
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
    return unique_scopes


def _key_lifetime(expires_in_days: int | None) -> timedelta:
    config = get_settings()
    days = expires_in_days if expires_in_days is not None else config.api_key_default_ttl_days
    if not 1 <= days <= config.api_key_max_ttl_days:
        raise ValidationError(
            {"expires_in_days": [f"Must be between 1 and {config.api_key_max_ttl_days} days."]}
        )
    return timedelta(days=days)


def _issue_api_key(
    *,
    actor: Actor,
    organization: Organization,
    workspace: Workspace | None,
    owner: User | None,
    service_account: ServiceAccount | None,
    name: str,
    scopes: list[str],
    lifetime: timedelta,
) -> CreatedAPIKey:
    generated = generate_key()
    with transaction.atomic():
        api_key = APIKey.objects.create(
            organization=organization,
            workspace=workspace,
            owner=owner,
            service_account=service_account,
            name=name.strip(),
            prefix=generated.prefix,
            secret_hash=generated.secret_hash,
            scopes=scopes,
            expires_at=timezone.now() + lifetime,
        )
        metadata: dict[str, Any] = {
            "name": api_key.name,
            "prefix": api_key.prefix,
            "scopes": scopes,
            "expires_at": api_key.expires_at,
        }
        if service_account is not None:
            metadata["service_account_id"] = service_account.pk
        record_event(
            action="api_key.created",
            actor=actor,
            organization_id=organization.pk,
            workspace_id=workspace.pk if workspace else None,
            resource_type="api_key",
            resource_id=api_key.pk,
            metadata=metadata,
        )
    return CreatedAPIKey(api_key=api_key, token=generated.token)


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
    _validate_workspace(organization, workspace)
    unique_scopes = _validated_scopes(scopes, workspace)
    held = (
        user_permissions(owner.pk, organization.pk, workspace.pk if workspace else None)
        or frozenset()
    )
    missing = set(unique_scopes) - held
    if missing:
        raise PermissionDenied(
            f"You cannot grant scopes you do not hold: {', '.join(sorted(missing))}."
        )
    return _issue_api_key(
        actor=actor,
        organization=organization,
        workspace=workspace,
        owner=owner,
        service_account=None,
        name=name,
        scopes=unique_scopes,
        lifetime=_key_lifetime(expires_in_days),
    )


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
            metadata={
                "prefix": locked.prefix,
                "reason": reason,
                **(
                    {"service_account_id": locked.service_account_id}
                    if locked.service_account_id
                    else {}
                ),
            },
        )
    return locked


# ---------------------------------------------------------------------------------------------
# Service accounts (IAM-015)
# ---------------------------------------------------------------------------------------------


def _audit_service_account(
    action: str, actor: Actor, service_account: ServiceAccount, **metadata: Any
) -> None:
    record_event(
        action=action,
        actor=actor,
        organization_id=service_account.organization_id,
        resource_type="service_account",
        resource_id=service_account.pk,
        metadata={"name": service_account.name, **metadata},
    )


def _name_taken() -> ConflictError:
    return ConflictError(
        "A service account with this name already exists in the organization.", code="name_taken"
    )


def create_service_account(
    *, actor: Actor, organization: Organization, creator: User, name: str, description: str
) -> ServiceAccount:
    try:
        with transaction.atomic():
            service_account = ServiceAccount.objects.create(
                organization=organization,
                name=name.strip(),
                description=description.strip(),
                created_by=creator,
            )
            _audit_service_account("service_account.created", actor, service_account)
    except IntegrityError as exc:
        raise _name_taken() from exc
    return service_account


def update_service_account(
    *, actor: Actor, service_account: ServiceAccount, changes: dict[str, str]
) -> ServiceAccount:
    applied = {
        field: value.strip()
        for field, value in changes.items()
        if getattr(service_account, field) != value.strip()
    }
    if not applied:
        return service_account
    previous = {field: getattr(service_account, field) for field in applied}
    try:
        with transaction.atomic():
            for field, value in applied.items():
                setattr(service_account, field, value)
            service_account.save(update_fields=list(applied))
            _audit_service_account(
                "service_account.updated",
                actor,
                service_account,
                changed=applied,
                previous=previous,
            )
    except IntegrityError as exc:
        raise _name_taken() from exc
    return service_account


def set_service_account_disabled(
    *, actor: Actor, service_account: ServiceAccount, disabled: bool
) -> ServiceAccount:
    """Disable (its API keys stop authenticating immediately) or re-enable a service account."""
    with transaction.atomic():
        locked = ServiceAccount.objects.select_for_update().get(pk=service_account.pk)
        if (locked.disabled_at is not None) == disabled:
            return locked
        locked.disabled_at = timezone.now() if disabled else None
        locked.save(update_fields=["disabled_at"])
        _audit_service_account(
            "service_account.disabled" if disabled else "service_account.enabled", actor, locked
        )
    return locked


def create_service_account_role_assignment(
    *,
    request: Any,
    actor: Actor,
    organization: Organization,
    service_account: ServiceAccount,
    grant: RoleGrant,
) -> RoleAssignment:
    """Same no-escalation rule as for people: the granter must hold every permission of the grant."""
    if service_account.organization_id != organization.pk:  # pragma: no cover - selector-guarded
        raise ValidationError({"service_account": ["Unknown service account."]})
    _validate_workspace(organization, grant.workspace)
    role = get_assignable_role(organization, grant.role_key)
    ensure_can_grant(request, organization, role, grant.workspace)
    try:
        with transaction.atomic():
            assignment = RoleAssignment.objects.create(
                scope_type=RoleAssignment.ScopeType.WORKSPACE
                if grant.workspace
                else RoleAssignment.ScopeType.ORGANIZATION,
                organization=organization,
                workspace=grant.workspace,
                role=role,
                service_account=service_account,
                created_by_id=actor.user_id,
            )
            _audit_assignment("role_assignment.created", actor, assignment)
    except IntegrityError as exc:
        raise ConflictError(
            "The service account already has this role at this scope.",
            code="duplicate_assignment",
        ) from exc
    return assignment


def delete_service_account_role_assignment(
    *, request: Any, actor: Actor, organization: Organization, assignment: RoleAssignment
) -> None:
    ensure_can_grant(request, organization, assignment.role, assignment.workspace)
    with transaction.atomic():
        _audit_assignment("role_assignment.deleted", actor, assignment)
        assignment.delete()


def create_service_account_api_key(
    *,
    request: Any,
    actor: Actor,
    organization: Organization,
    service_account: ServiceAccount,
    name: str,
    scopes: list[str],
    workspace: Workspace | None,
    expires_in_days: int | None,
) -> CreatedAPIKey:
    """Scopes must be held by the service account and by the creator (no escalation)."""
    if not service_account.is_active:
        raise ConflictError(
            "Enable the service account before creating keys for it.",
            code="service_account_disabled",
        )
    _validate_workspace(organization, workspace)
    unique_scopes = _validated_scopes(scopes, workspace)
    workspace_id = workspace.pk if workspace else None
    held_by_account = (
        service_account_permissions(service_account, organization.pk, workspace_id) or frozenset()
    )
    not_held = sorted(set(unique_scopes) - held_by_account)
    if not_held:
        raise ValidationError(
            {"scopes": [f"The service account does not hold: {', '.join(not_held)}."]}
        )
    held_by_creator = resolve_permissions(request, organization.pk, workspace_id) or frozenset()
    missing = sorted(set(unique_scopes) - held_by_creator)
    if missing:
        raise PermissionDenied(f"You cannot grant scopes you do not hold: {', '.join(missing)}.")
    return _issue_api_key(
        actor=actor,
        organization=organization,
        workspace=workspace,
        owner=None,
        service_account=service_account,
        name=name,
        scopes=unique_scopes,
        lifetime=_key_lifetime(expires_in_days),
    )
