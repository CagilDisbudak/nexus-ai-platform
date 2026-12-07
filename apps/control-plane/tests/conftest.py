"""Shared fixtures. Tests run against real PostgreSQL (Testcontainers or NEXUS_DATABASE_URL)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.core.cache import cache
from django.utils import timezone
from pydantic import SecretStr
from rest_framework.test import APIClient

from nexus_control.accounts.models import User
from nexus_control.accounts.services import IssuedTokens, start_session
from nexus_control.audit.actors import Actor
from nexus_control.config import get_settings
from nexus_control.iam.services import RoleGrant, create_role_assignment
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace
from nexus_control.tenancy.services import create_organization
from tests.helpers import PASSWORD

HIGH_RATES = {
    "login_ip": "1000/minute",
    "login_email": "1000/minute",
    "register": "1000/minute",
    "refresh": "1000/minute",
    "user": "10000/minute",
    "anon": "10000/minute",
}


@pytest.fixture(autouse=True)
def _isolated_cache_and_rates(settings: Any) -> Iterator[None]:
    """Fresh throttle counters per test and generous default rates (throttle tests lower them)."""
    cache.clear()
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": dict(HIGH_RATES),
    }
    yield
    cache.clear()


@pytest.fixture
def api() -> APIClient:
    return APIClient()


@pytest.fixture
def make_user(db: None) -> Callable[..., User]:
    counter = {"n": 0}

    def _make(
        email: str | None = None, display_name: str = "Test User", password: str = PASSWORD
    ) -> User:
        counter["n"] += 1
        return User.objects.create_user(
            email or f"user{counter['n']}@example.com", password, display_name
        )

    return _make


@dataclass
class Session:
    user: User
    tokens: IssuedTokens
    client: APIClient

    @property
    def access(self) -> str:
        return self.tokens.access.value


@pytest.fixture
def login(db: None) -> Callable[[User], Session]:
    def _login(user: User) -> Session:
        tokens = start_session(user=user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens.access.value}")
        return Session(user=user, tokens=tokens, client=client)

    return _login


@pytest.fixture
def make_org(db: None) -> Callable[..., Organization]:
    def _make(owner: User, name: str = "Acme Corp", slug: str | None = None) -> Organization:
        return create_organization(actor=Actor.for_user(owner), user=owner, name=name, slug=slug)

    return _make


class _GrantRequest:
    """Minimal request stand-in for service calls made on behalf of an administrator."""

    def __init__(self, user: User) -> None:
        self.user = user
        self.auth = None


@pytest.fixture
def add_member(db: None) -> Callable[..., OrganizationMembership]:
    """Add ``user`` to ``organization`` with roles, acting as an existing administrator."""

    def _add(
        organization: Organization,
        user: User,
        *,
        admin: User,
        roles: list[tuple[str, Workspace | None]] | None = None,
    ) -> OrganizationMembership:
        membership = OrganizationMembership.objects.create(
            organization=organization, user=user, added_by=admin
        )
        for role_key, workspace in roles or [("developer", None)]:
            create_role_assignment(
                request=_GrantRequest(admin),
                actor=Actor.for_user(admin),
                organization=organization,
                user=user,
                grant=RoleGrant(role_key=role_key, workspace=workspace),
            )
        return membership

    return _add


INTERNAL_SERVICE_TOKENS = {
    "mcp-hub": "hub-" + "h" * 40,
    "agent-engine": "agents-" + "a" * 40,
    "llm-gateway": "gateway-" + "g" * 40,
    "workflow-worker": "workflows-" + "w" * 40,
}


@pytest.fixture
def internal_clients(monkeypatch: pytest.MonkeyPatch) -> dict[str, APIClient]:
    """API clients authenticated as platform services (``/internal/v1``), keyed by service name."""
    config = get_settings().model_copy(
        update={
            "internal_service_tokens": {
                name: SecretStr(token) for name, token in INTERNAL_SERVICE_TOKENS.items()
            }
        }
    )
    monkeypatch.setattr("nexus_control.internal.authentication.get_settings", lambda: config)
    clients: dict[str, APIClient] = {}
    for name, token in INTERNAL_SERVICE_TOKENS.items():
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        clients[name] = client
    return clients


class Clock:
    """Moves ``django.utils.timezone.now`` forward for expiry tests (JWT validation keeps real time)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._offset = timedelta()
        real_now = timezone.now
        monkeypatch.setattr(timezone, "now", lambda: real_now() + self._offset)

    def advance(self, **delta: float) -> datetime:
        self._offset += timedelta(**delta)
        return timezone.now()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)
