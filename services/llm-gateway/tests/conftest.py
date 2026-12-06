"""Gateway test fixtures: real PostgreSQL (Testcontainers), migrated once; the app runs its real lifespan.

The control plane is replaced by ``FakeAuthorizer`` that honours the same contract as
``POST /internal/v1/authorize`` (that endpoint itself is tested in the control-plane suite). Everything else —
database, budgets, routing, providers, audit outbox — is the production code path.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from alembic import command
from sqlalchemy import text

from nexus_gateway.cli import alembic_config
from nexus_gateway.config import Settings
from nexus_gateway.errors import ProblemError
from nexus_gateway.main import create_app
from nexus_gateway.providers.deterministic import reset_fault_counters
from nexus_gateway.security.authz import AuthContext
from nexus_gateway.service import GatewayState

ALL_PERMISSIONS = frozenset({"model:read", "model:configure", "model:invoke", "usage:read"})
TABLES = (
    "providers, models, budgets, budget_periods, budget_reservations, usage_records, outbox_events"
)


@dataclass
class Principal:
    user_id: uuid.UUID
    email: str
    organization_id: uuid.UUID
    permissions: frozenset[str]
    workspaces: dict[uuid.UUID, str]
    api_key_id: uuid.UUID | None = None


@dataclass
class FakeAuthorizer:
    principals: dict[str, Principal] = field(default_factory=dict)
    calls: int = 0

    async def authorize(
        self, token: str, *, organization_id: uuid.UUID | None, workspace_id: uuid.UUID | None
    ) -> AuthContext:
        self.calls += 1
        principal = self.principals.get(token)
        if principal is None:
            raise ProblemError(401, "authentication_failed", "Invalid token.")
        if organization_id is not None and organization_id != principal.organization_id:
            raise ProblemError(404, "not_found", "Not found.")
        classification = None
        if workspace_id is not None:
            if workspace_id not in principal.workspaces:
                raise ProblemError(404, "not_found", "Not found.")
            classification = principal.workspaces[workspace_id]
        scoped = organization_id is not None or workspace_id is not None
        return AuthContext(
            principal_type="api_key" if principal.api_key_id else "user",
            user_id=principal.user_id,
            email=principal.email,
            display_name=principal.email.split("@")[0],
            api_key_id=principal.api_key_id,
            api_key_prefix="abcdefghijkl" if principal.api_key_id else None,
            organization_id=principal.organization_id if scoped else None,
            workspace_id=workspace_id,
            workspace_slug="ws" if workspace_id else None,
            data_classification=classification,
            permissions=principal.permissions if scoped else frozenset(),
        )


@dataclass
class Tenant:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    restricted_workspace_id: uuid.UUID
    admin_token: str
    admin_user_id: uuid.UUID


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated_database() -> None:
    command.upgrade(alembic_config(), "head")


@pytest.fixture
def settings(_migrated_database: None) -> Settings:
    return Settings(
        environment="test",
        background_tasks_enabled=False,
        retry_base_delay_seconds=0.0,
        retry_max_delay_seconds=0.0,
        circuit_failure_threshold=3,
        circuit_reset_seconds=30,
        authz_cache_ttl_seconds=0,
    )


@pytest.fixture
async def gateway(
    settings: Settings,
) -> AsyncIterator[tuple[httpx.AsyncClient, GatewayState, FakeAuthorizer]]:
    reset_fault_counters()
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        state: GatewayState = app.state.gateway
        authorizer = FakeAuthorizer()
        state.authorizer = authorizer  # type: ignore[assignment]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
            yield client, state, authorizer
        async with state.sessions() as session, session.begin():
            await session.execute(text(f"TRUNCATE {TABLES} CASCADE"))


@pytest.fixture
def client(gateway: tuple[httpx.AsyncClient, GatewayState, FakeAuthorizer]) -> httpx.AsyncClient:
    return gateway[0]


@pytest.fixture
def state(gateway: tuple[httpx.AsyncClient, GatewayState, FakeAuthorizer]) -> GatewayState:
    return gateway[1]


@pytest.fixture
def authorizer(gateway: tuple[httpx.AsyncClient, GatewayState, FakeAuthorizer]) -> FakeAuthorizer:
    return gateway[2]


def add_principal(
    authorizer: FakeAuthorizer,
    *,
    organization_id: uuid.UUID,
    workspaces: dict[uuid.UUID, str],
    permissions: frozenset[str] = ALL_PERMISSIONS,
    api_key: bool = False,
) -> tuple[str, uuid.UUID]:
    token = f"token-{uuid.uuid4().hex}"
    user_id = uuid.uuid4()
    authorizer.principals[token] = Principal(
        user_id=user_id,
        email=f"{user_id.hex[:8]}@example.com",
        organization_id=organization_id,
        permissions=permissions,
        workspaces=workspaces,
        api_key_id=uuid.uuid4() if api_key else None,
    )
    return token, user_id


@pytest.fixture
def tenant(authorizer: FakeAuthorizer) -> Tenant:
    organization_id, workspace_id, restricted_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    token, user_id = add_principal(
        authorizer,
        organization_id=organization_id,
        workspaces={workspace_id: "internal", restricted_id: "restricted"},
    )
    return Tenant(organization_id, workspace_id, restricted_id, token, user_id)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def create_provider(client: httpx.AsyncClient, tenant: Tenant, **body: Any) -> dict[str, Any]:
    payload = {"name": f"provider-{uuid.uuid4().hex[:6]}", "kind": "deterministic", **body}
    response = await client.post(
        f"/api/v1/organizations/{tenant.organization_id}/model-providers",
        json=payload,
        headers=auth(tenant.admin_token),
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def create_model(
    client: httpx.AsyncClient, tenant: Tenant, provider_id: str, alias: str, **body: Any
) -> dict[str, Any]:
    payload = {"provider_id": provider_id, "alias": alias, "provider_model": "echo-1", **body}
    response = await client.post(
        f"/api/v1/organizations/{tenant.organization_id}/models",
        json=payload,
        headers=auth(tenant.admin_token),
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def chat(
    client: httpx.AsyncClient, tenant: Tenant, *, workspace_id: uuid.UUID | None = None, **body: Any
) -> httpx.Response:
    payload = {
        "workspace_id": str(workspace_id or tenant.workspace_id),
        "messages": [{"role": "user", "content": "Summarize the transaction limit policy."}],
        "max_tokens": 64,
        **body,
    }
    return await client.post(
        "/api/v1/llm/chat/completions", json=payload, headers=auth(tenant.admin_token)
    )


def parse_sse(body: str) -> list[tuple[str, Any]]:
    import json

    events: list[tuple[str, Any]] = []
    for block in body.strip().split("\n\n"):
        name, data = "message", ""
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        events.append((name, data if data == "[DONE]" else json.loads(data)))
    return events


@pytest.fixture(autouse=True)
def _reset_faults() -> Iterator[None]:
    reset_fault_counters()
    yield
    reset_fault_counters()
