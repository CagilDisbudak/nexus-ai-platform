"""DRF permission classes and the tenant-scoped base view."""

from __future__ import annotations

from typing import ClassVar

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView

from nexus_control.audit.actors import Actor
from nexus_control.audit.models import Outcome
from nexus_control.audit.services import record_event
from nexus_control.iam.authorization import (
    AccessContext,
    resolve_organization_access,
    resolve_workspace_access,
)


class RequiresInteractiveSession(BasePermission):
    """Account and organization lifecycle operations are not available to API keys."""

    message = "This operation requires an interactive session; API keys are not accepted."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return not getattr(request.auth, "is_api_key", False)


class TenantPermission(BasePermission):
    """Checks the permission declared for the HTTP method against the view's tenant scope."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not isinstance(view, TenantScopedView):  # pragma: no cover - programming error
            raise TypeError("TenantPermission requires a TenantScopedView.")
        access = view.get_access()  # raises 404 for non-members
        required = view.get_required_permission(request)
        if required is None or access.has(required):
            return True
        record_event(
            action="authorization.denied",
            actor=Actor.from_request(request),
            outcome=Outcome.DENIED,
            organization_id=access.organization.pk,
            workspace_id=access.workspace.pk if access.workspace else None,
            metadata={"permission": required, "method": request.method, "path": request.path},
        )
        raise PermissionDenied(f"Missing permission: {required}.")


class TenantScopedView(APIView):
    """Base view for resources inside an organization or workspace.

    Subclasses declare ``required_permissions`` per HTTP method and implement ``resolve_access``.
    """

    permission_classes = [IsAuthenticated, TenantPermission]
    required_permissions: ClassVar[dict[str, str | None]] = {}
    _access: AccessContext | None = None

    def get_required_permission(self, request: Request) -> str | None:
        method = "GET" if request.method in {"HEAD", "OPTIONS"} else request.method
        if method not in self.required_permissions:
            raise PermissionDenied("Method not permitted on this resource.")
        return self.required_permissions[method]

    def resolve_access(self) -> AccessContext:  # pragma: no cover - abstract
        raise NotImplementedError

    def get_access(self) -> AccessContext:
        if self._access is None:
            self._access = self.resolve_access()
        return self._access

    def require(self, permission: str) -> None:
        """Additional checks inside a handler (for example ownership-dependent permissions)."""
        access = self.get_access()
        if not access.has(permission):
            raise PermissionDenied(f"Missing permission: {permission}.")


class OrganizationScopedView(TenantScopedView):
    def resolve_access(self) -> AccessContext:
        return resolve_organization_access(self.request, self.kwargs["organization_id"])


class WorkspaceScopedView(TenantScopedView):
    def resolve_access(self) -> AccessContext:
        return resolve_workspace_access(self.request, self.kwargs["workspace_id"])
