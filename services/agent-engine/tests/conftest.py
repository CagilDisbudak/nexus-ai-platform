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
from nexus_agents.clients import ApprovalRequiredError, Delegation, ModelReply, UpstreamError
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
        "integration:read",
        "tool:execute_read",
        "tool:execute_write",
        "repository:read",
        "sandbox:execute",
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
    approvals: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)
    cancelled: list[uuid.UUID] = field(default_factory=list)

    async def approval(self, approval_id: uuid.UUID) -> dict[str, Any]:
        if approval_id not in self.approvals:
            raise UpstreamError(404, "not_found", "Not found.")
        return {"id": str(approval_id), "status": self.approvals[approval_id]["status"]}

    async def cancel_approval(self, approval_id: uuid.UUID, reason: str) -> None:
        self.cancelled.append(approval_id)
        if self.approvals.get(approval_id, {}).get("status") == "pending":
            self.approvals[approval_id]["status"] = "cancelled"

    def decide(self, approval_id: str | uuid.UUID, status: str, comment: str | None = None) -> None:
        self.approvals[uuid.UUID(str(approval_id))].update(status=status, comment=comment)

    async def create_approval(
        self, credential: str, *, workspace_id: uuid.UUID, **fields: Any
    ) -> dict[str, Any]:
        """The internal approval API at its contract (stage approvals of SDLC executions)."""
        principal = self.authorizer.principals[credential]
        if "tool:execute_write" not in principal.permissions:
            raise UpstreamError(403, "permission_denied", "No.")
        key = fields["idempotency_key"]
        existing = next((i for i, a in self.approvals.items() if a["key"] == key), None)
        approval_id = existing or uuid.uuid4()
        self.approvals.setdefault(
            approval_id,
            {
                "status": "pending",
                "key": key,
                "digest": fields["action_hash"],
                "requester": principal.user_id,
                "consumed": False,
                "comment": None,
                "evidence": fields.get("evidence", ""),
                "tool": fields["tool"],
            },
        )
        return {"id": str(approval_id), "status": self.approvals[approval_id]["status"]}

    async def consume_approval(
        self, approval_id: uuid.UUID, credential: str, action_hash: str
    ) -> dict[str, Any]:
        approval = self.approvals[approval_id]
        principal = self.authorizer.principals[credential]
        if approval["requester"] != principal.user_id:
            raise UpstreamError(409, "approval_mismatch", "Different requester.")
        if approval["status"] != "approved":
            raise UpstreamError(
                409,
                f"approval_{approval['status']}",
                "Not approved.",
                {"decision_comment": approval["comment"]},
            )
        if approval["consumed"]:
            raise UpstreamError(409, "approval_already_used", "Already used.")
        if approval["digest"] != action_hash:
            raise UpstreamError(409, "approval_mismatch", "Different action.")
        approval["consumed"] = True
        return {
            "id": str(approval_id),
            "status": "approved",
            "decision_comment": approval["comment"],
        }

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


def _require(authorizer: FakeAuthorizer, token: str, permission: str) -> None:
    if permission not in authorizer.principals[token].permissions:
        raise UpstreamError(403, "permission_denied", f"Missing {permission}.")


@dataclass
class FakeCode:
    """Repositories in the knowledge engine at their HTTP contract."""

    authorizer: FakeAuthorizer
    repositories: dict[uuid.UUID, dict[str, str]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def _files(self, token: str, repository_id: uuid.UUID) -> dict[str, str]:
        _require(self.authorizer, token, "repository:read")
        if repository_id not in self.repositories:
            raise UpstreamError(404, "not_found", "Not found.")
        return self.repositories[repository_id]

    async def repository(self, token: str, repository_id: uuid.UUID) -> dict[str, Any]:
        self._files(token, repository_id)
        return {"id": str(repository_id), "name": "banking-api"}

    async def summary(self, token: str, repository_id: uuid.UUID) -> dict[str, Any]:
        files = self._files(token, repository_id)
        self.calls.append("summary")
        return {
            "languages": {"python": len(files)},
            "endpoints": ["GET /api/accounts/{id}/daily-limit/"],
            "limitations": ["Dynamic dispatch is not resolved."],
        }

    async def tree(self, token: str, repository_id: uuid.UUID) -> dict[str, Any]:
        return {"files": [{"path": p} for p in sorted(self._files(token, repository_id))]}

    async def file(self, token: str, repository_id: uuid.UUID, path: str) -> dict[str, Any]:
        files = self._files(token, repository_id)
        if path not in files:
            raise UpstreamError(404, "not_found", "No such file.")
        return {"path": path, "content": files[path]}

    async def search(
        self, token: str, repository_id: uuid.UUID, query: str, top_k: int
    ) -> dict[str, Any]:
        files = self._files(token, repository_id)
        return {"results": [{"path": p, "score": 0.8} for p in sorted(files)][:top_k]}

    async def impact(
        self, token: str, repository_id: uuid.UUID, params: dict[str, Any]
    ) -> dict[str, Any]:
        self._files(token, repository_id)
        return {"static": ["accounts/urls.py"], "inferred": []}


@dataclass
class FakeSandboxes:
    """The sandbox runner at its HTTP contract: one sandbox per root execution, files copied from the repository."""

    authorizer: FakeAuthorizer
    code: FakeCode
    sandboxes: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)
    runs: list[str] = field(default_factory=list)
    created: int = 0
    test_failures: int = 0

    def _box(self, sandbox_id: uuid.UUID) -> dict[str, Any]:
        return next(b for b in self.sandboxes.values() if b["id"] == sandbox_id)

    async def create(
        self,
        token: str,
        *,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> dict[str, Any]:
        _require(self.authorizer, token, "sandbox:execute")
        if execution_id not in self.sandboxes:
            files = await self.code.tree(token, repository_id)
            base = {
                f["path"]: self.code.repositories[repository_id][f["path"]] for f in files["files"]
            }
            self.sandboxes[execution_id] = {"id": uuid.uuid4(), "base": base, "files": dict(base)}
            self.created += 1
        return {"id": str(self.sandboxes[execution_id]["id"]), "status": "ready"}

    async def file(self, token: str, sandbox_id: uuid.UUID, path: str) -> dict[str, Any]:
        _require(self.authorizer, token, "repository:read")
        files = self._box(sandbox_id)["files"]
        if path not in files:
            raise UpstreamError(404, "not_found", "No such file.")
        return {"path": path, "content": files[path]}

    async def write(
        self, token: str, sandbox_id: uuid.UUID, path: str, content: str
    ) -> dict[str, Any]:
        _require(self.authorizer, token, "sandbox:execute")
        self._box(sandbox_id)["files"][path] = content
        return {"path": path, "size": len(content.encode())}

    async def diff(self, token: str, sandbox_id: uuid.UUID) -> dict[str, Any]:
        _require(self.authorizer, token, "repository:read")
        self.runs.append("diff")
        box = self._box(sandbox_id)
        changed = sorted(p for p, c in box["files"].items() if box["base"].get(p) != c)
        diff = "".join(
            f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n+{box['files'][p][:40]}\n"
            for p in changed
        )
        return {
            "diff": diff,
            "stat": f"{len(changed)} file(s) changed",
            "files_changed": len(changed),
            "truncated": False,
        }

    async def patch(self, token: str, sandbox_id: uuid.UUID, patch: str) -> dict[str, Any]:
        _require(self.authorizer, token, "sandbox:execute")
        raise UpstreamError(400, "patch_failed", "The fake sandbox applies files only.")

    async def run(
        self, token: str, sandbox_id: uuid.UUID, command: str, message: str | None = None
    ) -> dict[str, Any]:
        _require(self.authorizer, token, "sandbox:execute")
        box = self._box(sandbox_id)
        self.runs.append(command)
        changed = sorted(p for p, c in box["files"].items() if box["base"].get(p) != c)
        if command == "tests":
            failing = self.test_failures > 0
            self.test_failures = max(0, self.test_failures - 1)
            results = {
                "passed": 7 - failing,
                "failed": int(failing),
                "errors": 0,
                "skipped": 0,
                "cases": [
                    {"name": "test_limit_update", "status": "failed" if failing else "passed"}
                ],
            }
            return {
                "id": str(uuid.uuid4()),
                "exit_code": int(failing),
                "duration_ms": 900,
                "results": results,
                "stdout": "1 failed" if failing else "7 passed",
            }
        if command == "security_scan":
            return {
                "id": str(uuid.uuid4()),
                "exit_code": 0,
                "duration_ms": 400,
                "results": {"findings": [], "counts": {"HIGH": 0, "MEDIUM": 0, "LOW": 0}},
                "stdout": "",
            }
        if command == "diff":
            diff = "".join(
                f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n+{box['files'][p][:40]}\n"
                for p in changed
            )
            stat = f"{len(changed)} file(s) changed"
            return {
                "id": str(uuid.uuid4()),
                "exit_code": 0,
                "duration_ms": 50,
                "results": {"diff": diff, "stat": stat},
                "stdout": diff,
            }
        if command == "commit":
            return {
                "id": str(uuid.uuid4()),
                "exit_code": 0,
                "duration_ms": 60,
                "results": {"commit": "0f1e2d3c", "message": message},
                "stdout": "",
            }
        raise UpstreamError(400, "unknown_command", command)


McpHandler = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class FakeHub:
    """The MCP hub at its HTTP contract: catalog, per-category permissions, approvals bound to the exact call."""

    authorizer: FakeAuthorizer
    control_plane: FakeControlPlane
    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    handlers: dict[str, McpHandler] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    available: bool = True

    def add(self, name: str, risk: str, handler: McpHandler, description: str = "A tool.") -> None:
        approval = risk in {"external_write", "privileged", "destructive"}
        self.tools[name] = {
            "name": name,
            "description": description,
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": True},
            "risk_category": risk,
            "requires_approval": approval,
            "permission": "tool:execute_read" if risk == "read_only" else "tool:execute_write",
        }
        self.handlers[name] = handler

    async def catalog(self, token: str, *, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
        if not self.available:
            raise UpstreamError(503, "connection_error", "The MCP hub is unavailable.")
        principal = self.authorizer.principals[token]
        if "integration:read" not in principal.permissions:
            raise UpstreamError(403, "permission_denied", "No.")
        return list(self.tools.values())

    async def invoke(self, token: str, body: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        principal = self.authorizer.principals[token]
        entry = self.tools.get(body["tool"])
        if entry is None:
            raise UpstreamError(404, "tool_not_found", "No such tool.")
        if entry["permission"] not in principal.permissions:
            raise UpstreamError(403, "permission_denied", "Missing permission.")
        digest = json.dumps({"tool": body["tool"], "arguments": body["arguments"]}, sort_keys=True)
        approval_id = body.get("approval_id")
        if entry["requires_approval"]:
            if approval_id is None:
                key = f"{body['context']['execution_id']}:{body['context']['call_key']}:{digest}"
                existing = next(
                    (i for i, a in self.control_plane.approvals.items() if a["key"] == key), None
                )
                new_id = existing or uuid.uuid4()
                self.control_plane.approvals.setdefault(
                    new_id,
                    {
                        "status": "pending",
                        "key": key,
                        "digest": digest,
                        "requester": principal.user_id,
                        "consumed": False,
                        "comment": None,
                        "evidence": body["context"]["evidence"],
                    },
                )
                raise ApprovalRequiredError(
                    {
                        "id": str(new_id),
                        "status": "pending",
                        "action_hash": "h",
                        "expires_at": None,
                    },
                    "Needs approval.",
                )
            approval = self.control_plane.approvals[uuid.UUID(approval_id)]
            if approval["status"] != "approved":
                raise UpstreamError(
                    409,
                    f"approval_{approval['status']}",
                    "Not approved.",
                    {"decision_comment": approval["comment"]},
                )
            if approval["consumed"]:
                raise UpstreamError(409, "approval_already_used", "Already used.")
            if approval["digest"] != digest or approval["requester"] != principal.user_id:
                raise UpstreamError(409, "approval_mismatch", "Different action.")
            approval["consumed"] = True
        self.calls.append(body)
        result = self.handlers[body["tool"]](body["arguments"])
        return {
            "content": json.dumps(result),
            "structured": result,
            "is_error": False,
            "truncated": False,
            "approval_id": approval_id,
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
    hub: FakeHub
    code: FakeCode
    sandboxes: FakeSandboxes

    async def run(self, execution_id: str | uuid.UUID) -> str | None:
        return await run_execution(self.worker, uuid.UUID(str(execution_id)))


def _wire(
    rt: Runtime,
    authorizer: FakeAuthorizer,
    control: FakeControlPlane,
    gateway: FakeGateway,
    knowledge: FakeKnowledge,
    hub: FakeHub,
    code: FakeCode,
    sandboxes: FakeSandboxes,
) -> None:
    rt.authorizer = authorizer  # type: ignore[assignment]
    rt.control_plane = control  # type: ignore[assignment]
    rt.gateway = gateway  # type: ignore[assignment]
    rt.knowledge = knowledge  # type: ignore[assignment]
    rt.hub = hub  # type: ignore[assignment]
    rt.code = code  # type: ignore[assignment]
    rt.sandboxes = sandboxes  # type: ignore[assignment]


@pytest.fixture
async def env(settings: Settings) -> AsyncIterator[Env]:
    authorizer = FakeAuthorizer()
    control = FakeControlPlane(authorizer)
    gateway = FakeGateway()
    knowledge = FakeKnowledge()
    queue = RecordingQueue()
    hub = FakeHub(authorizer, control)
    code = FakeCode(authorizer)
    sandboxes = FakeSandboxes(authorizer, code)
    app = create_app(settings, jobs=queue)
    async with (
        app.router.lifespan_context(app),
        runtime(settings, with_checkpointer=True) as worker,
    ):
        state: AgentsState = app.state.agents
        _wire(state.rt, authorizer, control, gateway, knowledge, hub, code, sandboxes)
        _wire(worker, authorizer, control, gateway, knowledge, hub, code, sandboxes)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://agents.test") as client:
            yield Env(
                client,
                state,
                worker,
                authorizer,
                control,
                gateway,
                knowledge,
                queue,
                hub,
                code,
                sandboxes,
            )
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
