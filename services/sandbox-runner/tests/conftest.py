"""Sandbox runner fixtures.

Real PostgreSQL (Testcontainers or `NEXUS_SANDBOX_DATABASE_URL`) with the real schema, and a real Docker Engine with
the real sandbox image (built on first use from `infrastructure/docker/sandbox-python/Dockerfile`). Docker tests are
skipped, with the reason, when no Docker daemon is reachable. The control plane (authorization) and the knowledge
engine (repository snapshots) are replaced at their HTTP contracts. Every container a test creates carries this
session's unique `nexus.sandbox.instance` label and is removed afterwards.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess  # nosec B404 - fixed docker CLI calls in tests
import tarfile
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import docker  # type: ignore[import-untyped]
import httpx
import pytest
from sqlalchemy import select, text

from nexus_sandbox.backend import INSTANCE_LABEL, LABEL
from nexus_sandbox.cli import main as cli_main
from nexus_sandbox.config import Settings
from nexus_sandbox.knowledge import VERSION_HEADER, KnowledgeClient
from nexus_sandbox.main import create_app
from nexus_sandbox.models import OutboxEvent
from nexus_sandbox.runtime import Runtime
from nexus_testing.service_auth import FakeAuthorizer, add_principal

REPO_ROOT = Path(__file__).resolve().parents[3]
IMAGE = "nexus/sandbox-python:local"
DOCKERFILE = REPO_ROOT / "infrastructure/docker/sandbox-python/Dockerfile"
INSTANCE = f"test-{uuid.uuid4().hex[:10]}"
ALL = frozenset({"repository:read", "sandbox:execute"})
TABLES = "file_changes, sandbox_runs, sandboxes, outbox_events"

CALC = '''"""Synthetic sample code."""


def add(a: int, b: int) -> int:
    return a + b


def evaluate(expression: str) -> object:
    return eval(expression)  # deliberate Bandit finding (B307)
'''
TESTS = """from app.calc import add


def test_add_passes():
    assert add(2, 3) == 5


def test_add_fails():
    assert add(2, 2) == 5, "two plus two"
"""
NESTED_TEST = """from app.calc import add


def test_nested_passes():
    assert add(1, 1) == 2
    assert eval("1 + 1") == 2  # excluded from the security scan (test code)
"""
PROJECT: dict[str, str] = {
    "README.md": "# Synthetic project\n",
    "app/__init__.py": "",
    "app/calc.py": CALC,
    "app/tests/__init__.py": "",
    "app/tests/test_nested.py": NESTED_TEST,
    "tests/test_calc.py": TESTS,
}


def make_archive(
    files: dict[str, str | bytes], *, gz: bool = True, extra: list[tarfile.TarInfo] | None = None
) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz" if gz else "w") as archive:
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
        for info in extra or []:
            archive.addfile(info)
    return buffer.getvalue()


# --- Docker ---------------------------------------------------------------------------------------------------


def _docker_host() -> str | None:
    for candidate in (
        os.environ.get("NEXUS_SANDBOX_TEST_DOCKER_HOST"),
        os.environ.get("DOCKER_HOST"),
    ):
        if candidate:
            return candidate
    if Path("/var/run/docker.sock").exists():
        return "unix:///var/run/docker.sock"
    cli = shutil.which("docker")
    if cli is None:
        return None
    result = subprocess.run(  # noqa: S603  # nosec B603 - fixed arguments
        [cli, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    return result.stdout.strip() or None


@pytest.fixture(scope="session")
def docker_host() -> str:
    host = _docker_host()
    if host is None:
        pytest.skip("No Docker daemon configured (sandbox tests need a real Docker Engine).")
    try:
        client = docker.DockerClient(base_url=host, version="1.45", timeout=10)
        client.ping()
    except Exception as exc:  # noqa: BLE001 - any failure means Docker is unavailable
        pytest.skip(f"Docker daemon at {host} is not reachable: {type(exc).__name__}")
    client.close()
    return host


@pytest.fixture(scope="session")
def docker_client(docker_host: str) -> Iterator[Any]:
    client = docker.DockerClient(base_url=docker_host, version="1.45", timeout=60)
    yield client
    for container in client.containers.list(
        all=True, filters={"label": [f"{LABEL}=1", f"{INSTANCE_LABEL}={INSTANCE}"]}
    ):
        container.remove(force=True)
    client.close()


@pytest.fixture(scope="session")
def sandbox_image(docker_client: Any, docker_host: str) -> str:
    try:
        docker_client.images.get(IMAGE)
        return IMAGE
    except docker.errors.ImageNotFound:
        pass
    cli = shutil.which("docker")
    if cli is None:
        pytest.skip(f"{IMAGE} is missing and the docker CLI is not installed to build it.")
    result = subprocess.run(  # noqa: S603  # nosec B603 - fixed arguments
        [cli, "build", "-t", IMAGE, "-f", str(DOCKERFILE), str(DOCKERFILE.parent)],
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
        env={**os.environ, "DOCKER_HOST": docker_host},
    )
    if result.returncode != 0:
        pytest.fail(f"Building {IMAGE} failed:\n{result.stderr[-4000:]}")
    return IMAGE


def remove_instance_containers(client: Any) -> None:
    for container in client.containers.list(
        all=True, filters={"label": [f"{LABEL}=1", f"{INSTANCE_LABEL}={INSTANCE}"]}
    ):
        container.remove(force=True)


# --- application ----------------------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated() -> None:
    cli_main(["migrate"])


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "background_tasks_enabled": False,
        "authz_cache_ttl_seconds": 0,
        "instance_name": INSTANCE,
        "memory_limit_mb": 256,
        "command_timeout_seconds": 120,
        "max_output_bytes": 16_384,
        "log_format": "console",
        **overrides,
    }
    return Settings(**values)


@pytest.fixture
def settings(_migrated: None, docker_host: str, sandbox_image: str) -> Settings:
    # NEXUS_SANDBOX_TEST_RUNNER_DOCKER_HOST points only the runner at another endpoint (for example the restricted
    # socket proxy); fixtures keep managing images and probe containers through the direct connection.
    runner_host = os.environ.get("NEXUS_SANDBOX_TEST_RUNNER_DOCKER_HOST") or docker_host
    return make_settings(docker_host=runner_host, sandbox_image=sandbox_image)


@dataclass
class FakeKnowledge:
    """The knowledge engine's `GET /repositories/{id}/archive` contract, with the caller's credential checked."""

    authorizer: FakeAuthorizer
    archives: dict[uuid.UUID, bytes] = field(default_factory=dict)
    versions: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    status: int | None = None

    def add(self, archive: bytes) -> uuid.UUID:
        repository_id = uuid.uuid4()
        self.archives[repository_id] = archive
        self.versions[repository_id] = uuid.uuid4()
        return repository_id

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status is not None:
            return httpx.Response(
                self.status, json={"code": "upstream", "detail": "Upstream said no."}
            )
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.authorizer.principals:
            return httpx.Response(
                401, json={"code": "authentication_failed", "detail": "Bad token."}
            )
        parts = request.url.path.split("/")
        if parts[:5] != ["", "api", "v1", "knowledge", "repositories"] or parts[6:] != ["archive"]:
            return httpx.Response(404, json={"code": "not_found", "detail": "No route."})
        repository_id = uuid.UUID(parts[5])
        if repository_id not in self.archives:
            return httpx.Response(404, json={"code": "not_found", "detail": "Not found."})
        version = request.url.params.get("version_id") or str(self.versions[repository_id])
        return httpx.Response(
            200,
            content=self.archives[repository_id],
            headers={"content-type": "application/gzip", VERSION_HEADER: version},
        )


@dataclass
class Tenant:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    token: str
    user_id: uuid.UUID

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@dataclass
class Env:
    client: httpx.AsyncClient
    rt: Runtime
    authorizer: FakeAuthorizer
    knowledge: FakeKnowledge
    docker: Any
    repository_id: uuid.UUID

    async def audit_events(self) -> list[dict[str, Any]]:
        async with self.rt.sessions() as session:
            rows = await session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))
            return [dict(r.payload) for r in rows]


@pytest.fixture
async def env(settings: Settings, docker_client: Any) -> AsyncIterator[Env]:
    async with environment(settings, docker_client) as created:
        yield created


class environment:  # noqa: N801 - used like a function
    """An app with fakes at the control plane and knowledge engine contracts (async context manager)."""

    def __init__(self, settings: Settings, docker_client: Any) -> None:
        self.settings = settings
        self.docker_client = docker_client

    async def __aenter__(self) -> Env:
        self.app = create_app(self.settings)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        rt: Runtime = self.app.state.sandbox
        authorizer = FakeAuthorizer()
        knowledge = FakeKnowledge(authorizer)
        rt.authorizer = authorizer  # type: ignore[assignment]
        self.knowledge_http = httpx.AsyncClient(transport=httpx.MockTransport(knowledge.handle))
        rt.knowledge = KnowledgeClient(
            self.knowledge_http,
            base_url="http://knowledge-engine:8000",
            max_bytes=self.settings.max_archive_bytes,
        )
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://sandbox.test", timeout=600
        )
        return Env(
            self.client,
            rt,
            authorizer,
            knowledge,
            self.docker_client,
            knowledge.add(make_archive(PROJECT)),
        )

    async def __aexit__(self, *exc: object) -> None:
        rt: Runtime = self.app.state.sandbox
        try:
            await self.client.aclose()
            await self.knowledge_http.aclose()
            remove_instance_containers(self.docker_client)
            async with rt.sessions() as session, session.begin():
                await session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
        finally:
            await self.lifespan.__aexit__(None, None, None)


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


async def create(
    env: Env, tenant: Tenant, repository_id: uuid.UUID | None = None, **body: Any
) -> httpx.Response:
    payload = {
        "workspace_id": str(tenant.workspace_id),
        "repository_id": str(repository_id or env.repository_id),
        **{k: str(v) if isinstance(v, uuid.UUID) else v for k, v in body.items()},
    }
    return await env.client.post("/api/v1/sandboxes", json=payload, headers=tenant.headers)


async def ready_sandbox(env: Env, tenant: Tenant, **body: Any) -> dict[str, Any]:
    response = await create(env, tenant, **body)
    assert response.status_code == 201, response.text
    sandbox = dict(response.json())
    assert sandbox["status"] == "ready"
    return sandbox


async def run(
    env: Env, tenant: Tenant, sandbox_id: str, command: str, **body: Any
) -> httpx.Response:
    return await env.client.post(
        f"/api/v1/sandboxes/{sandbox_id}/runs",
        json={"command": command, **body},
        headers=tenant.headers,
    )


async def put_file(
    env: Env, tenant: Tenant, sandbox_id: str, path: str, content: str
) -> httpx.Response:
    return await env.client.put(
        f"/api/v1/sandboxes/{sandbox_id}/files",
        json={"path": path, "content": content},
        headers=tenant.headers,
    )
