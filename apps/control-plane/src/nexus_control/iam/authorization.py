"""Effective-permission evaluation and tenant access resolution.

Rules (ADR-0010):
* Only active members of an active organization have any permissions in it. Service accounts (IAM-015) are
  never members: they have permissions only in their own organization, and only while enabled.
* Organization-level checks use organization-scoped assignments; workspace-level checks in workspace W use
  organization-scoped assignments plus assignments on W.
* API keys intersect their scopes with the principal's current permissions (the owner's, or the service
  account's), and are bound to one organization (and optionally one workspace, in which case only
  workspace-level scopes apply).
* Non-members get ``404`` (no existence disclosure); members without a permission get ``403``.

Authorization helpers accept anything with DRF-request-like ``user`` and ``auth`` attributes, so internal
service APIs can evaluate a forwarded credential the same way.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.db.models import Q, QuerySet
from rest_framework.exceptions import NotFound

from nexus_control.accounts.authentication import current_user
from nexus_control.iam.catalog import (
    MEMBER_BASELINE_PERMISSIONS,
    PERMISSIONS_BY_CODE,
    ScopeLevel,
    permissions_applicable_at,
)
from nexus_control.iam.models import APIKey, RoleAssignment, ServiceAccount
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace

_CACHE_ATTRIBUTE = "_nexus_permission_cache"
PermissionCache = dict[tuple[uuid.UUID, uuid.UUID | None], frozenset[str] | None]


@dataclass(frozen=True, slots=True)
class AccessContext:
    organization: Organization
    workspace: Workspace | None
    permissions: frozenset[str]

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def request_api_key(request: Any) -> APIKey | None:
    auth = getattr(request, "auth", None)
    return auth if isinstance(auth, APIKey) else None


def request_service_account(request: Any) -> ServiceAccount | None:
    """The service account a request acts as (authenticated with one of its API keys), if any."""
    principal = getattr(request, "user", None)
    return principal if isinstance(principal, ServiceAccount) else None


def request_user_id(request: Any) -> uuid.UUID | None:
    """The acting person's ID, or ``None`` when a service account acts."""
    if request_service_account(request) is not None:
        return None
    return current_user(request).pk


def principal_assignments(request: Any) -> Q:
    """Filter for the role assignments held by the request's principal."""
    service_account = request_service_account(request)
    if service_account is not None:
        return Q(service_account_id=service_account.pk)
    return Q(user_id=current_user(request).pk)


def is_active_member(user_id: uuid.UUID, organization_id: uuid.UUID) -> bool:
    return OrganizationMembership.objects.filter(
        user_id=user_id,
        organization_id=organization_id,
        status=OrganizationMembership.Status.ACTIVE,
    ).exists()


def _assignment_permissions(
    assignments: Q, organization_id: uuid.UUID, workspace_id: uuid.UUID | None
) -> frozenset[str]:
    scope_filter = Q(workspace__isnull=True)
    if workspace_id is not None:
        scope_filter |= Q(workspace_id=workspace_id)
    rows = (
        RoleAssignment.objects.filter(assignments, organization_id=organization_id)
        .filter(scope_filter)
        .values_list("scope_type", "role__permissions__code")
    )
    granted: set[str] = set(MEMBER_BASELINE_PERMISSIONS)
    for scope_type, code in rows:
        if not code:  # a role without permissions yields NULL through the outer join
            continue
        level = (
            ScopeLevel.ORGANIZATION
            if scope_type == RoleAssignment.ScopeType.ORGANIZATION
            else ScopeLevel.WORKSPACE
        )
        granted |= permissions_applicable_at(frozenset({code}), level)
    return frozenset(granted)


def user_permissions(
    user_id: uuid.UUID, organization_id: uuid.UUID, workspace_id: uuid.UUID | None = None
) -> frozenset[str] | None:
    """Return the user's effective permissions, or ``None`` if the user is not an active member."""
    if not is_active_member(user_id, organization_id):
        return None
    return _assignment_permissions(Q(user_id=user_id), organization_id, workspace_id)


def service_account_permissions(
    service_account: ServiceAccount,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
) -> frozenset[str] | None:
    """Effective permissions of a service account, or ``None`` outside its organization or when disabled.

    Like members, service accounts hold the baseline (``organization:read``, ``role:read``) in their own
    organization.
    """
    if service_account.organization_id != organization_id or not service_account.is_active:
        return None
    return _assignment_permissions(
        Q(service_account_id=service_account.pk), organization_id, workspace_id
    )


def platform_permissions(user_id: uuid.UUID) -> frozenset[str]:
    codes = RoleAssignment.objects.filter(
        user_id=user_id, scope_type=RoleAssignment.ScopeType.PLATFORM
    ).values_list("role__permissions__code", flat=True)
    return frozenset(code for code in codes if code)


def _apply_api_key(
    key: APIKey, permissions: frozenset[str], workspace_id: uuid.UUID | None
) -> frozenset[str] | None:
    if key.workspace_id is not None:
        if workspace_id is not None and workspace_id != key.workspace_id:
            return None
        allowed = {
            code
            for code in key.scopes
            if code in PERMISSIONS_BY_CODE
            and PERMISSIONS_BY_CODE[code].scope_level is ScopeLevel.WORKSPACE
        }
    else:
        allowed = set(key.scopes)
    return permissions & (frozenset(allowed) | MEMBER_BASELINE_PERMISSIONS)


def resolve_permissions(
    request: Any, organization_id: uuid.UUID, workspace_id: uuid.UUID | None = None
) -> frozenset[str] | None:
    """Effective permissions of the request's principal, cached per request."""
    cache: PermissionCache = getattr(request, _CACHE_ATTRIBUTE, None) or {}
    cache_key = (organization_id, workspace_id)
    if cache_key in cache:
        return cache[cache_key]

    key = request_api_key(request)
    service_account = request_service_account(request)
    permissions: frozenset[str] | None
    if key is not None and key.organization_id != organization_id:
        permissions = None
    else:
        if service_account is not None:
            permissions = service_account_permissions(
                service_account, organization_id, workspace_id
            )
        else:
            permissions = user_permissions(current_user(request).pk, organization_id, workspace_id)
        if permissions is not None and key is not None:
            permissions = _apply_api_key(key, permissions, workspace_id)

    cache[cache_key] = permissions
    setattr(request, _CACHE_ATTRIBUTE, cache)
    return permissions


def has_workspace_level_permission(permissions: frozenset[str]) -> bool:
    return any(
        PERMISSIONS_BY_CODE[code].scope_level is ScopeLevel.WORKSPACE
        for code in permissions
        if code in PERMISSIONS_BY_CODE
    )


def resolve_organization_access(request: Any, organization_id: uuid.UUID) -> AccessContext:
    organization = Organization.objects.filter(
        pk=organization_id, status=Organization.Status.ACTIVE
    ).first()
    if organization is None:
        raise NotFound()
    permissions = resolve_permissions(request, organization.pk)
    if permissions is None:
        raise NotFound()
    return AccessContext(organization=organization, workspace=None, permissions=permissions)


def workspace_access(
    request: Any, organization: Organization, workspace: Workspace
) -> AccessContext | None:
    """Access to a workspace already known to belong to ``organization``; ``None`` if not addressable."""
    permissions = resolve_permissions(request, organization.pk, workspace.pk)
    # Principals without any workspace-level permission here cannot learn that the workspace exists.
    if permissions is None or not has_workspace_level_permission(permissions):
        return None
    return AccessContext(organization=organization, workspace=workspace, permissions=permissions)


def resolve_workspace_access(request: Any, workspace_id: uuid.UUID) -> AccessContext:
    workspace = (
        Workspace.objects.select_related("organization")
        .filter(pk=workspace_id, organization__status=Organization.Status.ACTIVE)
        .first()
    )
    if workspace is None:
        raise NotFound()
    access = workspace_access(request, workspace.organization, workspace)
    if access is None:
        raise NotFound()
    return access


def workspaces_with_permission(
    request: Any, organization: Organization, permission: str
) -> QuerySet[Workspace]:
    """Workspaces of ``organization`` in which the principal holds the workspace-level ``permission``."""
    queryset = Workspace.objects.filter(organization=organization)
    key = request_api_key(request)
    if key is not None and key.workspace_id is not None:
        queryset = queryset.filter(pk=key.workspace_id)

    org_permissions = resolve_permissions(request, organization.pk) or frozenset()
    if permission in org_permissions:
        return queryset
    if key is not None and permission not in key.scopes:
        return queryset.none()
    workspace_ids = RoleAssignment.objects.filter(
        principal_assignments(request),
        organization=organization,
        scope_type=RoleAssignment.ScopeType.WORKSPACE,
        role__permissions__code=permission,
    ).values("workspace_id")
    return queryset.filter(pk__in=workspace_ids)


def accessible_workspaces(request: Any, organization: Organization) -> QuerySet[Workspace]:
    """Workspaces of ``organization`` the principal may read."""
    return workspaces_with_permission(request, organization, "workspace:read")
