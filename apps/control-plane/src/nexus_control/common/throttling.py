"""Rate limiting backed by the shared cache (Redis in deployed environments).

Rates are read from Django settings at request time (DRF caches them at import), so tests and operators can
change them without restarting. Client identity uses the trusted-proxy-aware client IP.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle

from nexus_control.common.network import get_client_ip

if TYPE_CHECKING:  # DRF imports throttle classes while defining APIView; avoid the import cycle.
    from rest_framework.request import Request
    from rest_framework.views import APIView


class ConfigurableRateThrottle(SimpleRateThrottle):
    scope: str = ""

    def get_rate(self) -> str | None:
        framework = cast(dict[str, Any], getattr(settings, "REST_FRAMEWORK", {}))
        rates = cast(dict[str, str], framework.get("DEFAULT_THROTTLE_RATES", {}))
        return rates.get(self.scope)

    def get_ident(self, request: Request) -> str:
        return get_client_ip(request._request) or "unknown"

    def get_cache_key(self, request: Request, view: APIView) -> str | None:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PrincipalRateThrottle(ConfigurableRateThrottle):
    """Per-principal limit for authenticated traffic."""

    scope = "user"

    def get_cache_key(self, request: Request, view: APIView) -> str | None:
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return None
        auth = request.auth
        ident = f"key:{auth.pk}" if getattr(auth, "is_api_key", False) else f"user:{user.pk}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class AnonymousRateThrottle(ConfigurableRateThrottle):
    scope = "anon"

    def get_cache_key(self, request: Request, view: APIView) -> str | None:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return None
        return super().get_cache_key(request, view)


class LoginIPRateThrottle(ConfigurableRateThrottle):
    scope = "login_ip"


class LoginEmailRateThrottle(ConfigurableRateThrottle):
    """Limits attempts against one account regardless of the source address."""

    scope = "login_email"

    def get_cache_key(self, request: Request, view: APIView) -> str | None:
        data: Any = request.data
        email = data.get("email") if isinstance(data, dict) else None
        if not isinstance(email, str) or not email.strip():
            return None
        return self.cache_format % {"scope": self.scope, "ident": email.strip().lower()}


class RegisterRateThrottle(ConfigurableRateThrottle):
    scope = "register"


class RefreshRateThrottle(ConfigurableRateThrottle):
    scope = "refresh"
