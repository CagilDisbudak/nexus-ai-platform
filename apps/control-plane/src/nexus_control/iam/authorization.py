"""Effective-permission evaluation and tenant access resolution.

Rules (ADR-0010):
* Only active members of an active organization have any permissions in it.
* Organization-level checks use organization-scoped assignments; workspace-level checks in workspace W use
  organization-scoped assignments plus assignments on W.
* API keys intersect their scopes with the owner's current permissions, and are bound to one organization
  (and optionally one workspace, in which case only workspace-level scopes apply).
* Non-members get ``404`` (no existence disclosure); members without a permission get ``403``.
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
from nexus_control.iam.models import APIKey, RoleAssignment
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


def is_active_member(user_id: uuid.UUID, organization_id: uuid.UUID) -> bool:
    return OrganizationMembership.objects.filter(
        user_id=user_id,
        organization_id=organization_id,
        status=OrganizationMembership.Status.ACTIVE,
    ).exists()


def user_permissions(
    user_id: uuid.UUID, organization_id: uuid.UUID, workspace_id: uuid.UUID | None = None
) -> frozenset[str] | None:
    """Return the user's effective permissions, or ``None`` if the user is not an active member."""
    if not is_active_member(user_id, organization_id):
        return None
    scope_filter = Q(workspace__isnull=True)
    if workspace_id is not None:
        scope_filter |= Q(workspace_id=workspace_id)
    rows = (
        RoleAssignment.objects.filter(user_id=user_id, organization_id=organization_id)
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
    permissions: frozenset[str] | None
    if key is not None and key.organization_id != organization_id:
        permissions = None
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


def resolve_workspace_access(request: Any, workspace_id: uuid.UUID) -> AccessContext:
    workspace = (
        Workspace.objects.select_related("organization")
        .filter(pk=workspace_id, organization__status=Organization.Status.ACTIVE)
        .first()
    )
    if workspace is None:
        raise NotFound()
    permissions = resolve_permissions(request, workspace.organization_id, workspace.pk)
    # Principals without any workspace-level permission here cannot learn that the workspace exists.
    if permissions is None or not has_workspace_level_permission(permissions):
        raise NotFound()
    return AccessContext(
        organization=workspace.organization, workspace=workspace, permissions=permissions
    )


def accessible_workspaces(request: Any, organization: Organization) -> QuerySet[Workspace]:
    """Workspaces of ``organization`` the principal may read."""
    queryset = Workspace.objects.filter(organization=organization)
    key = request_api_key(request)
    if key is not None and key.workspace_id is not None:
        queryset = queryset.filter(pk=key.workspace_id)

    org_permissions = resolve_permissions(request, organization.pk) or frozenset()
    if "workspace:read" in org_permissions:
        return queryset
    if key is not None and "workspace:read" not in key.scopes:
        return queryset.none()
    workspace_ids = RoleAssignment.objects.filter(
        user_id=current_user(request).pk,
        organization=organization,
        scope_type=RoleAssignment.ScopeType.WORKSPACE,
        role__permissions__code="workspace:read",
    ).values("workspace_id")
    return queryset.filter(pk__in=workspace_ids)
