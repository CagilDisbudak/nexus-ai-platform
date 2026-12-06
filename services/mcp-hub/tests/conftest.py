"""MCP hub fixtures.

Real PostgreSQL (Testcontainers or `NEXUS_HUB_DATABASE_URL`) with the real schema. MCP servers are real MCP
servers (the demonstration server and purpose-built hostile ones) reached through the official SDK in process;
`test_transports.py` also uses real stdio and Streamable HTTP. The control plane (authorization and the approval
center) is replaced at its HTTP contract.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from sqlalchemy import text

from nexus_hub.cli import alembic_config
from nexus_hub.config import Settings
from nexus_hub.connector import Endpoint
from nexus_hub.main import create_app
from nexus_hub.policy import action_hash
from nexus_hub.runtime import Runtime
from nexus_mcp_demo.server import build_server
from nexus_mcp_demo.store import Store
from nexus_service.errors import ProblemError
from nexus_testing.service_auth import FakeAuthorizer, add_principal

ALL = frozenset(
    {
        "integration:read",
        "integration:manage",
        "tool:execute_read",
        "tool:execute_write",
        "approval:read",
    }
)
TABLES = "tool_invocations, mcp_tools, mcp_servers, outbox_events"
STDIO = '{"demo": {"command": "nexus-mcp-demo", "args": ["--transport", "stdio"], "description": "Demo service desk"}}'


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated() -> None:
    from alembic import command

    command.upgrade(alembic_config(), "head")


@pytest.fixture
def settings(_migrated: None) -> Settings:
    return Settings(
        environment="test",
        background_tasks_enabled=False,
        authz_cache_ttl_seconds=0,
        stdio_servers=STDIO,  # type: ignore[arg-type]
    )


@dataclass
class FakeApprovals:
    """The control plane's approval center at its contract: hash recomputed, single use, requester bound."""

    authorizer: FakeAuthorizer
    requests: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)
    keys: dict[str, uuid.UUID] = field(default_factory=dict)

    async def create(
        self, credential: str, *, workspace_id: uuid.UUID, **fields: Any
    ) -> dict[str, Any]:
        principal = self.authorizer.principals[credential]
        if "tool:execute_write" not in principal.permissions:
            raise ProblemError(403, "permission_denied", "No.")
        if action_hash(fields["action"]) != fields["action_hash"]:
            raise ProblemError(400, "action_hash_mismatch", "Hash mismatch.")
        if fields["idempotency_key"] in self.keys:
            return self.requests[self.keys[fields["idempotency_key"]]]
        approval_id = uuid.uuid4()
        self.requests[approval_id] = {
            "id": str(approval_id),
            "status": "pending",
            "requester": principal.user_id,
            "workspace_id": workspace_id,
            "expires_at": (
                datetime.now(UTC) + timedelta(seconds=fields["expires_in_seconds"])
            ).isoformat(),
            "consumed": False,
            "decision_comment": None,
            **fields,
        }
        self.keys[fields["idempotency_key"]] = approval_id
        return self.requests[approval_id]

    def decide(self, approval_id: str | uuid.UUID, status: str, comment: str | None = None) -> None:
        request = self.requests[uuid.UUID(str(approval_id))]
        request["status"] = status
        request["decision_comment"] = comment

    async def consume(self, approval_id: uuid.UUID, credential: str, digest: str) -> dict[str, Any]:
        request = self.requests.get(approval_id)
        if request is None:
            raise ProblemError(404, "not_found", "Not found.")
        principal = self.authorizer.principals[credential]
        if request["status"] != "approved":
            raise ProblemError(
                409,
                f"approval_{request['status']}",
                "Not approved.",
                extra={"decision_comment": request["decision_comment"]},
            )
        if request["consumed"]:
            raise ProblemError(409, "approval_already_used", "Already used.")
        if request["action_hash"] != digest or request["requester"] != principal.user_id:
            raise ProblemError(409, "approval_mismatch", "Different action or requester.")
        request["consumed"] = True
        return request


ServerFactory = Callable[[], MCPServer[Any]]


@dataclass
class InProcessConnector:
    """Connects to in-process MCP servers by URL or stdio key (`servers[key]` builds the server)."""

    servers: dict[str, ServerFactory]
    endpoints: list[Endpoint] = field(default_factory=list)

    @asynccontextmanager
    async def connect(self, endpoint: Endpoint) -> AsyncIterator[Client]:
        self.endpoints.append(endpoint)
        key = endpoint.stdio_server or (endpoint.url or "").rsplit("/", 1)[-1]
        if key not in self.servers:
            raise ConnectionError(f"Connection refused by {key}")
        async with Client(self.servers[key](), cache=None) as client:
            yield client


@dataclass
class Env:
    client: httpx.AsyncClient
    rt: Runtime
    authorizer: FakeAuthorizer
    approvals: FakeApprovals
    connector: InProcessConnector
    store: Store


@dataclass
class Tenant:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    token: str
    user_id: uuid.UUID

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@pytest.fixture
async def env(settings: Settings) -> AsyncIterator[Env]:
    authorizer = FakeAuthorizer()
    approvals = FakeApprovals(authorizer)
    store = Store()
    connector = InProcessConnector({"demo": lambda: build_server(store)})
    app = create_app(settings, connector=connector)
    async with app.router.lifespan_context(app):
        rt: Runtime = app.state.hub
        rt.authorizer = authorizer  # type: ignore[assignment]
        rt.approvals = approvals  # type: ignore[assignment]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://hub.test") as client:
            yield Env(client, rt, authorizer, approvals, connector, store)
        async with rt.sessions() as session, session.begin():
            await session.execute(text(f"TRUNCATE {TABLES} CASCADE"))


def make_tenant(
    env: Env, permissions: frozenset[str] = ALL, *, like: Tenant | None = None
) -> Tenant:
    organization_id = like.organization_id if like else uuid.uuid4()
    workspace_id = like.workspace_id if like else uuid.uuid4()
    token, user_id = add_principal(
        env.authorizer,
        organization_id=organization_id,
        workspaces={workspace_id: "internal"},
        permissions=permissions,
    )
    return Tenant(organization_id, workspace_id, token, user_id)


@pytest.fixture
def tenant(env: Env) -> Tenant:
    return make_tenant(env)


async def register(env: Env, tenant: Tenant, key: str = "desk", **body: Any) -> dict[str, Any]:
    payload = {"workspace_id": str(tenant.workspace_id), "key": key, "name": key.title(), **body}
    payload.setdefault("transport", "stdio")
    if payload["transport"] == "stdio":
        payload.setdefault("stdio_server", "demo")
    response = await env.client.post(
        "/api/v1/integrations/servers", json=payload, headers=tenant.headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def tools_of(env: Env, tenant: Tenant) -> dict[str, dict[str, Any]]:
    response = await env.client.get(
        "/api/v1/integrations/tools",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    return {t["name"]: t for t in response.json()}


async def enable(env: Env, tenant: Tenant, tool: dict[str, Any], **policy: Any) -> dict[str, Any]:
    response = await env.client.patch(
        f"/api/v1/integrations/tools/{tool['id']}",
        json={"enabled": True, **policy},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def invoke(
    env: Env, tenant: Tenant, tool: str, arguments: dict[str, Any], **extra: Any
) -> httpx.Response:
    return await env.client.post(
        "/api/v1/integrations/tools/invoke",
        json={
            "workspace_id": str(tenant.workspace_id),
            "tool": tool,
            "arguments": arguments,
            **extra,
        },
        headers=tenant.headers,
    )
