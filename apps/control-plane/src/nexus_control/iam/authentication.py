"""DRF authentication for API keys (``X-API-Key: nxs_…`` or ``Authorization: Bearer nxs_…``).

A personal key authenticates as its owner (``request.user`` is the ``User``); a service-account key
authenticates as the service account (``request.user`` is the ``ServiceAccount``). ``request.auth`` is the key
in both cases.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from nexus_control.accounts.authentication import bearer_token
from nexus_control.accounts.models import User
from nexus_control.iam.api_keys import KEY_PREFIX, hash_secret, parse_key, secret_matches
from nexus_control.iam.models import APIKey, ServiceAccount

_LAST_USED_WRITE_INTERVAL = timedelta(minutes=1)


def key_principal(key: APIKey) -> User | ServiceAccount:
    """The principal a usable key acts for; raises ``AuthenticationFailed`` if it may not act."""
    if not key.is_usable:
        raise AuthenticationFailed(
            "The API key is revoked or expired.", code="authentication_failed"
        )
    if key.service_account is not None:
        if not key.service_account.is_active:
            raise AuthenticationFailed(
                "The service account is disabled.", code="authentication_failed"
            )
        return key.service_account
    if key.owner is None or not key.owner.is_active:
        raise AuthenticationFailed(
            "The key owner's account is disabled.", code="authentication_failed"
        )
    return key.owner


def authenticate_api_key(raw: str) -> tuple[User | ServiceAccount, APIKey]:
    """Validate an API key and the principal it acts for; raises ``AuthenticationFailed``."""
    parsed = parse_key(raw)
    if parsed is None:
        raise AuthenticationFailed("Malformed API key.", code="authentication_failed")

    key = (
        APIKey.objects.select_related("owner", "service_account")
        .filter(prefix=parsed.prefix)
        .first()
    )
    if key is None:
        hash_secret(parsed.secret)  # equalize timing with the known-prefix path
        raise AuthenticationFailed("Invalid API key.", code="authentication_failed")
    if not secret_matches(parsed.secret, key.secret_hash):
        raise AuthenticationFailed("Invalid API key.", code="authentication_failed")
    principal = key_principal(key)

    now = timezone.now()
    if key.last_used_at is None or now - key.last_used_at > _LAST_USED_WRITE_INTERVAL:
        APIKey.objects.filter(pk=key.pk).update(last_used_at=now)
        key.last_used_at = now
    return principal, key


class APIKeyAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[User | ServiceAccount, APIKey] | None:
        raw = request.headers.get("X-API-Key")
        if raw is None:
            token = bearer_token(request)
            if token is None or not token.startswith(KEY_PREFIX):
                return None
            raw = token
        return authenticate_api_key(raw)

    def authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="nexus"'
