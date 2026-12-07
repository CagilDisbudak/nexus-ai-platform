"""Workflow worker fixtures.

Real PostgreSQL (Testcontainers or `NEXUS_WORKFLOWS_DATABASE_URL`) with the real schema. Flowable's REST API, the
control plane's internal API, and the platform services are replaced at their HTTP contracts by `World`, so the
worker's own clients are exercised too. Live Flowable behaviour is verified against the real bridge separately
(TASKS.md, Phase 8 verification).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from nexus_workflows.cli import main as cli_main
from nexus_workflows.clients import ControlPlane, Flowable, Services
from nexus_workflows.config import Settings
from nexus_workflows.db import async_sessions, create_async
from nexus_workflows.engine import Engine
from nexus_workflows.runtime import service_urls
from sqlalchemy import text

TABLES = "job_records, pending_approvals, saga_steps, processed_events, dead_letters, outbox_events"
BRIDGE = "http://workflow-bridge:8080"
CONTROL = "http://control-plane:8000"

ServiceHandler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated() -> None:
    cli_main(["migrate"])


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "worker_enabled": False,
        "authz_cache_ttl_seconds": 0,
        "log_format": "console",
        "bridge_url": BRIDGE,
        "control_plane_url": CONTROL,
        "approval_poll_seconds": 7,
        "task_poll_seconds": 0.01,
        **overrides,
    }
    return Settings(**values)


def problem(status: int, code: str, detail: str = "", **extra: Any) -> httpx.Response:
    return httpx.Response(status, json={"code": code, "detail": detail or code, **extra})


@dataclass
class World:
    """Flowable, the control plane, and the platform services at their HTTP contracts."""

    organization_id: uuid.UUID = field(default_factory=uuid.uuid4)
    workspace_id: uuid.UUID = field(default_factory=uuid.uuid4)
    # Flowable
    jobs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    completed: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed: list[dict[str, Any]] = field(default_factory=list)
    bpmn_errors: list[dict[str, Any]] = field(default_factory=list)
    waiting: dict[tuple[str, str], str] = field(default_factory=dict)
    correlated: list[dict[str, Any]] = field(default_factory=list)
    active_instances: set[str] = field(default_factory=set)
    # Control plane
    runs: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)
    reports: list[dict[str, Any]] = field(default_factory=list)
    approvals: dict[str, dict[str, Any]] = field(default_factory=dict)
    approval_requests: list[dict[str, Any]] = field(default_factory=list)
    cancelled_approvals: list[str] = field(default_factory=list)
    delegation_refusal: httpx.Response | None = None
    # Platform services: (method, path) -> handler
    routes: dict[tuple[str, str], ServiceHandler] = field(default_factory=dict)
    service_calls: list[httpx.Request] = field(default_factory=list)

    # --- setup helpers ---------------------------------------------------------------------------------------

    def run(self, graph: dict[str, Any], **extra: Any) -> uuid.UUID:
        run_id = uuid.uuid4()
        self.runs[run_id] = {
            "id": str(run_id),
            "organization_id": str(self.organization_id),
            "workspace_id": str(self.workspace_id),
            "active": True,
            "graph": graph,
            "inputs": {},
            "http_requests_enabled": False,
            **extra,
        }
        return run_id

    def job(self, run_id: uuid.UUID, element_id: str, topic: str, **variables: Any) -> str:
        job_id = uuid.uuid4().hex
        instance = f"pi-{run_id.hex[:8]}"
        self.active_instances.add(instance)
        self.jobs.setdefault(topic, []).append(
            {
                "id": job_id,
                "processInstanceId": instance,
                "elementId": element_id,
                "executionId": f"ex-{job_id[:8]}",
                "retries": 3,
                "variables": [
                    {"name": name, "value": value}
                    for name, value in {"nexus_run_id": str(run_id), **variables}.items()
                ],
            }
        )
        return job_id

    def route(self, method: str, path: str, handler: ServiceHandler | dict[str, Any]) -> None:
        if isinstance(handler, dict):
            body = handler
            self.routes[(method, path)] = lambda _request: httpx.Response(200, json=body)
        else:
            self.routes[(method, path)] = handler

    # --- transport -------------------------------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(BRIDGE):
            if request.headers.get("authorization") != "Bearer bridge-token":
                return problem(401, "unauthorized")
            return self._flowable(request)
        if url.startswith(CONTROL):
            if request.headers.get("authorization") != "Bearer worker-token":
                return problem(401, "authentication_failed")
            return self._control(request)
        self.service_calls.append(request)
        if request.headers.get("authorization") != "Bearer delegated":
            return problem(401, "authentication_failed")
        handler = self.routes.get((request.method, request.url.path))
        if handler is None:
            return problem(404, "not_found", f"No fake route {request.method} {request.url.path}.")
        return handler(request)

    def _flowable(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/external-job-api/acquire/jobs":
            jobs = self.jobs.pop(body["topic"], [])[: body["numberOfTasks"]]
            return httpx.Response(200, json=jobs)
        if path.endswith("/complete"):
            job_id = path.split("/")[-2]
            self.completed[job_id] = {v["name"]: v["value"] for v in body.get("variables", [])}
            return httpx.Response(204)
        if path.endswith("/fail"):
            self.failed.append({"job_id": path.split("/")[-2], **body})
            return httpx.Response(204)
        if path.endswith("/bpmnError"):
            self.bpmn_errors.append(
                {
                    "job_id": path.split("/")[-2],
                    "code": body["errorCode"],
                    "variables": {v["name"]: v["value"] for v in body.get("variables", [])},
                }
            )
            return httpx.Response(204)
        if path == "/process-api/runtime/executions" and request.method == "GET":
            key = (
                request.url.params["processInstanceId"],
                request.url.params["messageEventSubscriptionName"],
            )
            execution = self.waiting.get(key)
            return httpx.Response(200, json={"data": [{"id": execution}] if execution else []})
        if path.startswith("/process-api/runtime/executions/") and request.method == "PUT":
            execution = path.rsplit("/", 1)[-1]
            for key, value in list(self.waiting.items()):
                if value == execution:
                    del self.waiting[key]
            self.correlated.append(
                {
                    "execution": execution,
                    "message": body["messageName"],
                    "variables": {v["name"]: v["value"] for v in body.get("variables", [])},
                }
            )
            return httpx.Response(200, json={})
        if path.startswith("/process-api/runtime/process-instances/"):
            instance = path.rsplit("/", 1)[-1]
            return httpx.Response(200 if instance in self.active_instances else 404, json={})
        return problem(404, "not_found")

    def _control(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        body = json.loads(request.content) if request.content else {}
        if parts[:3] == ["internal", "v1", "workflow-runs"]:
            run = self.runs.get(uuid.UUID(parts[3]))
            if run is None:
                return problem(404, "not_found")
            if len(parts) == 4:
                return httpx.Response(200, json=run)
            if parts[4] == "delegation":
                if self.delegation_refusal is not None:
                    return self.delegation_refusal
                if not run["active"]:
                    return problem(409, "run_not_active")
                return httpx.Response(200, json={"token": "delegated"})
            if parts[4] == "report":
                self.reports.append({"run_id": parts[3], **body})
                if body["kind"] == "failed":
                    run["active"] = False
                return httpx.Response(200, json={"status": "ok"})
        if parts[:3] == ["internal", "v1", "approvals"]:
            if len(parts) == 3:
                self.approval_requests.append(body)
                if body.get("token") != "delegated":
                    return problem(401, "authentication_failed")
                for approval in self.approvals.values():
                    if approval["idempotency_key"] == body["idempotency_key"]:
                        return httpx.Response(200, json=approval)
                approval_id = str(uuid.uuid4())
                self.approvals[approval_id] = {
                    "id": approval_id,
                    "status": "pending",
                    "idempotency_key": body["idempotency_key"],
                    "decisions": [],
                }
                return httpx.Response(201, json=self.approvals[approval_id])
            approval = self.approvals.get(parts[3])
            if approval is None:
                return problem(404, "not_found")
            if len(parts) == 5 and parts[4] == "cancel":
                self.cancelled_approvals.append(parts[3])
                approval["status"] = "cancelled"
            return httpx.Response(200, json=approval)
        return problem(404, "not_found")


@dataclass
class Env:
    world: World
    engine: Engine
    settings: Settings


async def make_engine(settings: Settings, world: World) -> tuple[Engine, httpx.AsyncClient, Any]:
    database = create_async(settings.async_database_url)
    # Late binding: tests replace `world.handle` to inject failures.
    transport = httpx.MockTransport(lambda request: world.handle(request))  # noqa: PLW0108
    http = httpx.AsyncClient(transport=transport)
    engine = Engine(
        settings=settings,
        sessions=async_sessions(database),
        flowable=Flowable(http, base_url=BRIDGE, token="bridge-token", worker_id="test-worker"),
        control_plane=ControlPlane(http, base_url=CONTROL, token="worker-token"),
        services=Services(http, service_urls(settings)),
    )
    return engine, http, database


async def truncate(engine: Engine) -> None:
    async with engine.sessions() as session, session.begin():
        await session.execute(text(f"TRUNCATE {TABLES}"))


@pytest.fixture
async def env(_migrated: None) -> AsyncIterator[Env]:
    settings = make_settings()
    world = World()
    engine, http, database = await make_engine(settings, world)
    try:
        yield Env(world, engine, settings)
    finally:
        await truncate(engine)
        await http.aclose()
        await database.dispose()


def graph(*nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": edges or []}
