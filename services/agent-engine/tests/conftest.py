"""Agent engine fixtures.

Real PostgreSQL (Testcontainers or `NEXUS_AGENTS_DATABASE_URL`) with the real schema and LangGraph checkpointer.
The control plane (authorization, delegations), the LLM gateway, and the knowledge engine are replaced at
their HTTP contracts. Executions run through the production `run_execution`; the queue only records IDs, and
tests run (or crash and resume) executions explicitly.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from nexus_agents.cli import setup_checkpointer
from nexus_agents.clients import Delegation, ModelReply, UpstreamError
from nexus_agents.config import Settings
from nexus_agents.engine import run_execution
from nexus_agents.factory import runtime
from nexus_agents.main import create_app
from nexus_agents.runtime import Runtime
from nexus_agents.state import AgentsState
from nexus_testing.service_auth import FakeAuthorizer, Principal, add_principal

ALL = frozenset(
    {
        "agent:read",
        "agent:configure",
        "agent:execute",
        "memory:read",
        "memory:manage",
        "model:invoke",
        "knowledge:query",
    }
)
TABLES = (
    "tool_invocations, execution_events, artifacts, idempotency_records, executions, agent_versions, agents, "
    "skill_versions, skills, memory_records, outbox_events, checkpoints, checkpoint_blobs, checkpoint_writes"
)
SKILLS_DIR = str(Path(__file__).resolve().parents[3] / "skills")


class WorkerKilled(BaseException):
    """Simulates a worker process dying mid-run (not an error the engine can handle)."""


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated(tmp_path_factory: pytest.TempPathFactory) -> None:
    from alembic import command

    from nexus_agents.cli import alembic_config

    command.upgrade(alembic_config(), "head")
    asyncio.run(setup_checkpointer(Settings(environment="test")))


@pytest.fixture
def settings(_migrated: None) -> Settings:
    return Settings(
        environment="test",
        background_tasks_enabled=False,
        authz_cache_ttl_seconds=0,
        stale_execution_seconds=60,
        skills_catalog_dir=SKILLS_DIR,
    )


@dataclass
class FakeControlPlane:
    authorizer: FakeAuthorizer
    issued: list[dict[str, Any]] = field(default_factory=list)

    async def delegate(
        self,
        credential: str,
        *,
        workspace_id: uuid.UUID,
        scopes: list[str],
        ttl_seconds: int,
        reference: str,
    ) -> Delegation:
        caller = self.authorizer.principals[credential]
        token = f"delegation-{uuid.uuid4().hex}"
        # The delegation acts as the caller, limited to the requested scopes (as in the control plane).
        self.authorizer.principals[token] = Principal(
            user_id=caller.user_id,
            email=caller.email,
            organization_id=caller.organization_id,
            permissions=frozenset(scopes) & caller.permissions,
            workspaces=dict(caller.workspaces),
            api_key_id=caller.api_key_id,
        )
        self.issued.append(
            {"token": token, "scopes": scopes, "reference": reference, "ttl": ttl_seconds}
        )
        return Delegation(
            token,
            str(uuid.uuid4()),
            datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            sorted(scopes),
        )


Responder = Callable[[dict[str, Any]], dict[str, Any]]


def reply(
    content: str = "", tool_calls: list[dict[str, Any]] | None = None, tokens: int = 50
) -> dict[str, Any]:
    return {"content": content, "tool_calls": tool_calls or [], "tokens": tokens}


def call(name: str, arguments: dict[str, Any], call_id: str | None = None) -> dict[str, Any]:
    return {
        "id": call_id or f"call_{uuid.uuid4().hex[:8]}",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def agent_of(body: dict[str, Any]) -> str:
    system = body["messages"][0]["content"]
    return (
        "supervisor"
        if "Supervisor agent" in system
        else "research"
        if "Research agent" in system
        else "custom"
    )


def last_role(body: dict[str, Any]) -> str:
    return str(body["messages"][-1]["role"])


@dataclass
class FakeGateway:
    responder: Responder | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)
    fail_with: UpstreamError | None = None
    kill_on_call: int | None = None
    after_call: Callable[[int], Awaitable[None]] | None = None

    async def complete(self, token: str, body: dict[str, Any], *, timeout: float) -> ModelReply:
        self.calls.append({"token": token, "body": body})
        if self.kill_on_call is not None and len(self.calls) == self.kill_on_call:
            self.kill_on_call = None
            raise WorkerKilled
        if self.fail_with is not None:
            raise self.fail_with
        assert self.responder is not None
        out = self.responder(body)
        if self.after_call is not None:
            await self.after_call(len(self.calls))
        tokens = int(out.get("tokens", 50))
        return ModelReply(
            content=out.get("content", ""),
            tool_calls=out.get("tool_calls", []),
            finish_reason="tool_calls" if out.get("tool_calls") else "stop",
            model_alias="test-model",
            simulated=False,
            prompt_tokens=tokens // 2,
            completion_tokens=tokens - tokens // 2,
            cost_usd="0.00001",
            cost_basis="operational_estimate",
            warnings=[],
        )


@dataclass
class FakeKnowledge:
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def search(
        self,
        token: str,
        *,
        workspace_id: uuid.UUID,
        query: str,
        top_k: int,
        knowledge_base_ids: list[uuid.UUID],
    ) -> dict[str, Any]:
        self.calls.append({"token": token, "query": query, "kbs": knowledge_base_ids})
        return {
            "status": "answered",
            "sources": [
                {
                    "number": 1,
                    "document_title": "Refund policy",
                    "version_number": 2,
                    "section": "Customer refund policy",
                    "page": None,
                    "passage": "Refunds are issued within 14 days after the item arrives.",
                    "score": 0.71,
                }
            ],
        }


@dataclass
class RecordingQueue:
    queued: list[uuid.UUID] = field(default_factory=list)

    def run(self, execution_id: uuid.UUID, correlation_id: str) -> None:
        self.queued.append(execution_id)


@dataclass
class Env:
    client: httpx.AsyncClient
    state: AgentsState
    worker: Runtime
    authorizer: FakeAuthorizer
    control_plane: FakeControlPlane
    gateway: FakeGateway
    knowledge: FakeKnowledge
    queue: RecordingQueue

    async def run(self, execution_id: str | uuid.UUID) -> str | None:
        return await run_execution(self.worker, uuid.UUID(str(execution_id)))


def _wire(
    rt: Runtime,
    authorizer: FakeAuthorizer,
    control: FakeControlPlane,
    gateway: FakeGateway,
    knowledge: FakeKnowledge,
) -> None:
    rt.authorizer = authorizer  # type: ignore[assignment]
    rt.control_plane = control  # type: ignore[assignment]
    rt.gateway = gateway  # type: ignore[assignment]
    rt.knowledge = knowledge  # type: ignore[assignment]


@pytest.fixture
async def env(settings: Settings) -> AsyncIterator[Env]:
    authorizer = FakeAuthorizer()
    control = FakeControlPlane(authorizer)
    gateway = FakeGateway()
    knowledge = FakeKnowledge()
    queue = RecordingQueue()
    app = create_app(settings, jobs=queue)
    async with (
        app.router.lifespan_context(app),
        runtime(settings, with_checkpointer=True) as worker,
    ):
        state: AgentsState = app.state.agents
        _wire(state.rt, authorizer, control, gateway, knowledge)
        _wire(worker, authorizer, control, gateway, knowledge)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agents.test") as client:
            yield Env(client, state, worker, authorizer, control, gateway, knowledge, queue)
        async with state.rt.sessions() as session, session.begin():
            await session.execute(text(f"TRUNCATE {TABLES} CASCADE"))


@dataclass
class Tenant:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    token: str
    user_id: uuid.UUID

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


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


async def install_defaults(env: Env, tenant: Tenant) -> dict[str, dict[str, Any]]:
    response = await env.client.post(
        "/api/v1/agents/defaults",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    return {agent["key"]: agent for agent in response.json()}


async def submit(
    env: Env, tenant: Tenant, agent: str, task: str, *, key: str | None = None, **extra: Any
) -> httpx.Response:
    headers = dict(tenant.headers)
    if key:
        headers["Idempotency-Key"] = key
    return await env.client.post(
        "/api/v1/agents/executions",
        json={"workspace_id": str(tenant.workspace_id), "agent": agent, "task": task, **extra},
        headers=headers,
    )


async def create_agent(env: Env, tenant: Tenant, key: str, **config: Any) -> dict[str, Any]:
    body = {
        "workspace_id": str(tenant.workspace_id),
        "key": key,
        "name": key.title(),
        "config": {"system_prompt": "You are a custom agent.", **config},
    }
    response = await env.client.post("/api/v1/agents", json=body, headers=tenant.headers)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def detail(env: Env, tenant: Tenant, execution_id: str) -> dict[str, Any]:
    response = await env.client.get(
        f"/api/v1/agents/executions/{execution_id}", headers=tenant.headers
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def events(env: Env, tenant: Tenant, execution_id: str) -> list[dict[str, Any]]:
    response = await env.client.get(
        f"/api/v1/agents/executions/{execution_id}/events", headers=tenant.headers
    )
    return list(response.json())


def supervisor_research_responder(*, report: bool = True, parallel: bool = False) -> Responder:
    """Supervisor delegates (once or twice in parallel), Research searches, Supervisor saves a report."""

    def respond(body: dict[str, Any]) -> dict[str, Any]:
        agent, role = agent_of(body), last_role(body)
        if agent == "research":
            if role == "user":
                return reply(
                    "I will search the knowledge base.",
                    [call("knowledge_search", {"query": "refund duration"})],
                )
            return reply("Refunds take 14 days (Refund policy, v2).")
        tool_results = [m for m in body["messages"] if m["role"] == "tool"]
        if role == "user":
            calls = [
                call(
                    "delegate_to_agent",
                    {"agent": "research", "task": "How long do refunds take?"},
                    "c1",
                )
            ]
            if parallel:
                calls.append(
                    call(
                        "delegate_to_agent",
                        {"agent": "research", "task": "Are there exceptions?"},
                        "c2",
                    )
                )
            return reply("I will ask the research agent.", calls)
        if report and not any('"saved": true' in m["content"] for m in tool_results):
            return reply(
                "Saving the report.",
                [
                    call(
                        "create_report",
                        {"title": "Refunds", "content": "# Refunds\n14 days."},
                        "r1",
                    )
                ],
            )
        return reply("Refunds take 14 days (Refund policy, v2). The report is saved.")

    return respond
