"""Authentication of platform services calling ``/internal/v1`` (ADR-0014).

Each service has its own high-entropy token (``NEXUS_INTERNAL_SERVICE_TOKENS="name:token,..."``) sent as
``Authorization: Bearer <token>``. Internal routes are never exposed by the edge.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from nexus_control.config import get_settings


@dataclass(frozen=True, slots=True)
class ServicePrincipal:
    name: str
    is_authenticated: bool = True
    is_service: bool = True

    @property
    def pk(self) -> str:
        return f"service:{self.name}"


def identify_service(token: str) -> ServicePrincipal | None:
    """Return the service owning ``token`` (constant-time comparison against every configured token)."""
    match: ServicePrincipal | None = None
    for name, expected in get_settings().internal_service_tokens.items():
        if hmac.compare_digest(token.encode(), expected.get_secret_value().encode()):
            match = ServicePrincipal(name=name)
    return match


class ServiceTokenAuthentication(BaseAuthentication):
    """No ``authenticate_header``: failures are reported as 403 so they never look like subject errors."""

    def authenticate(self, request: Request) -> tuple[ServicePrincipal, None] | None:
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            return None
        try:
            token = parts[1].decode("ascii")
        except UnicodeDecodeError:
            return None
        principal = identify_service(token)
        return (principal, None) if principal is not None else None


class IsInternalService(BasePermission):
    message = "A valid internal service token is required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(getattr(request.user, "is_service", False))
