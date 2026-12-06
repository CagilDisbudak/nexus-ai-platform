"""Knowledge engine fixtures.

Real PostgreSQL and Qdrant (Testcontainers, or `NEXUS_KNOWLEDGE_DATABASE_URL` and
`NEXUS_KNOWLEDGE_TEST_QDRANT_URL`), a filesystem object store, and the labeled deterministic embedder.
Ingestion jobs run inline through the production pipeline instead of RabbitMQ (the queue transport is
exercised by the Compose end-to-end test). The control plane and the LLM gateway are replaced at their
HTTP contracts: `FakeAuthorizer` and `FakeGateway`.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from qdrant_client import QdrantClient
from sqlalchemy import text

from nexus_knowledge.answering import GatewayClient
from nexus_knowledge.cli import alembic_config
from nexus_knowledge.code.indexing import index_repository_version, purge_repository
from nexus_knowledge.config import Settings
from nexus_knowledge.db import create_sync, sync_sessions
from nexus_knowledge.ingestion import (
    IngestionDeps,
    ingest_version,
    purge_document,
    purge_knowledge_base,
)
from nexus_knowledge.main import create_app
from nexus_knowledge.state import KnowledgeState
from nexus_knowledge.storage import FileObjectStore, ObjectStore
from nexus_knowledge.vectors import VectorIndex
from nexus_testing.service_auth import FakeAuthorizer, add_principal

QDRANT_IMAGE = "qdrant/qdrant:v1.20.3"
ALL_PERMISSIONS = frozenset(
    {
        "knowledge:read",
        "knowledge:manage",
        "knowledge:query",
        "model:invoke",
        "repository:read",
        "repository:manage",
    }
)
TABLES = (
    "chunks, document_versions, documents, knowledge_bases, outbox_events, code_edges, "
    "code_dependencies, code_symbols, code_files, code_repository_versions, code_repositories"
)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def _migrated_database() -> None:
    command.upgrade(alembic_config(), "head")


@pytest.fixture(scope="session")
def qdrant_url() -> Iterator[str]:
    configured = os.environ.get("NEXUS_KNOWLEDGE_TEST_QDRANT_URL")
    if configured:
        yield configured
        return
    from testcontainers.core.container import DockerContainer

    container = DockerContainer(QDRANT_IMAGE).with_exposed_ports(6333)
    container.start()
    try:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(6333)}"
        deadline = time.monotonic() + 60
        while True:
            try:
                if httpx.get(f"{url}/readyz", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("Qdrant did not become ready")
            time.sleep(0.5)
        yield url
    finally:
        container.stop()


@pytest.fixture
def settings(_migrated_database: None, qdrant_url: str, tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        embedding_backend="deterministic",
        object_store="filesystem",
        filesystem_root=str(tmp_path / "objects"),
        qdrant_url=qdrant_url,
        background_tasks_enabled=False,
        authz_cache_ttl_seconds=0,
        max_upload_bytes=2 * 1_048_576,
        code_examples_dir=str(tmp_path / "examples"),
        code_max_archive_bytes=1_048_576,
    )


class FlakyStore:
    """Wraps a store and fails reads while `failing` is set (simulates an object store outage)."""

    def __init__(self, inner: ObjectStore) -> None:
        self.inner = inner
        self.failing = False

    def ensure_ready(self) -> None:
        self.inner.ensure_ready()

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.inner.put(key, data, content_type)

    def get(self, key: str) -> bytes:
        if self.failing:
            from nexus_knowledge.storage import ObjectStoreError

            raise ObjectStoreError("simulated outage")
        return self.inner.get(key)

    def delete_prefix(self, prefix: str) -> int:
        return self.inner.delete_prefix(prefix)

    def exists(self, prefix: str) -> bool:
        """Test helper: whether any object is stored under `prefix` (filesystem store only)."""
        root = Path(getattr(self.inner, "_root", "."))
        return (root / prefix).exists() and any((root / prefix).rglob("*"))


@dataclass
class InlineJobQueue:
    """Runs jobs synchronously through the production pipeline functions."""

    deps: IngestionDeps
    run_ingestion: bool = True
    ingested: list[uuid.UUID] = field(default_factory=list)
    outcomes: list[str] = field(default_factory=list)
    indexed: list[uuid.UUID] = field(default_factory=list)
    index_outcomes: list[str] = field(default_factory=list)

    def ingest(self, version_id: uuid.UUID, correlation_id: str) -> None:
        self.ingested.append(version_id)
        if self.run_ingestion:
            self.outcomes.append(ingest_version(self.deps, version_id))

    def purge_document(self, document_id: uuid.UUID) -> None:
        purge_document(self.deps, document_id)

    def purge_knowledge_base(self, knowledge_base_id: uuid.UUID) -> None:
        purge_knowledge_base(self.deps, knowledge_base_id)

    def index_repository(self, version_id: uuid.UUID, correlation_id: str) -> None:
        self.indexed.append(version_id)
        if self.run_ingestion:
            self.index_outcomes.append(index_repository_version(self.deps, version_id))

    def purge_repository(self, repository_id: uuid.UUID) -> None:
        purge_repository(self.deps, repository_id)


@dataclass
class FakeGateway:
    """Stands in for `POST /api/v1/llm/chat/completions` and records what it was sent."""

    reply: str = "Refunds take 14 days [1]."
    status: int = 200
    problem: dict[str, Any] = field(default_factory=dict)
    simulated: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        import json

        self.requests.append(
            {"headers": dict(request.headers), "body": json.loads(request.content)}
        )
        if self.status != 200:
            return httpx.Response(self.status, json=self.problem)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": self.reply},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 12, "total_tokens": 132},
                "nexus": {
                    "model_alias": "test-model",
                    "provider_kind": "deterministic" if self.simulated else "lm_studio",
                    "simulated": self.simulated,
                    "cost": {"amount_usd": "0.00001", "basis": "operational_estimate"},
                    "warnings": [],
                },
            },
        )


@dataclass
class Env:
    client: httpx.AsyncClient
    state: KnowledgeState
    authorizer: FakeAuthorizer
    jobs: InlineJobQueue
    store: FlakyStore
    gateway: FakeGateway
    index: VectorIndex
    deps: IngestionDeps


@pytest.fixture
async def env(settings: Settings) -> AsyncIterator[Env]:
    store = FlakyStore(FileObjectStore(settings.filesystem_root))
    store.ensure_ready()
    index = VectorIndex(QdrantClient(url=settings.qdrant_url, timeout=30))
    engine = create_sync(settings.sync_database_url)
    deps = IngestionDeps(
        settings=settings, sessions=sync_sessions(engine), store=store, index=index
    )
    jobs = InlineJobQueue(deps)
    app = create_app(settings, index=index, store=store, jobs=jobs)
    fake_gateway = FakeGateway()
    async with app.router.lifespan_context(app):
        state: KnowledgeState = app.state.knowledge
        authorizer = FakeAuthorizer()
        state.authorizer = authorizer  # type: ignore[assignment]
        gateway_http = httpx.AsyncClient(transport=httpx.MockTransport(fake_gateway.handler))
        state.gateway = GatewayClient(gateway_http, "http://llm-gateway")
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://knowledge.test"
        ) as client:
            yield Env(client, state, authorizer, jobs, store, fake_gateway, index, deps)
        await gateway_http.aclose()
        async with state.sessions() as session, session.begin():
            await session.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    engine.dispose()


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
    authorizer: FakeAuthorizer, permissions: frozenset[str] = ALL_PERMISSIONS
) -> Tenant:
    organization_id, workspace_id = uuid.uuid4(), uuid.uuid4()
    token, user_id = add_principal(
        authorizer,
        organization_id=organization_id,
        workspaces={workspace_id: "internal"},
        permissions=permissions,
    )
    return Tenant(organization_id, workspace_id, token, user_id)


@pytest.fixture
def tenant(env: Env) -> Tenant:
    return make_tenant(env.authorizer)


async def create_kb(env: Env, tenant: Tenant, **body: Any) -> dict[str, Any]:
    payload = {
        "workspace_id": str(tenant.workspace_id),
        "name": f"kb-{uuid.uuid4().hex[:6]}",
        **body,
    }
    response = await env.client.post(
        "/api/v1/knowledge/bases", json=payload, headers=tenant.headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def upload(
    env: Env, tenant: Tenant, kb_id: str, filename: str, content: bytes, *, title: str | None = None
) -> httpx.Response:
    data = {"title": title} if title else None
    return await env.client.post(
        f"/api/v1/knowledge/bases/{kb_id}/documents",
        files={"file": (filename, content)},
        data=data,
        headers=tenant.headers,
    )


async def ask(env: Env, tenant: Tenant, question: str, **body: Any) -> httpx.Response:
    payload = {
        "workspace_id": str(tenant.workspace_id),
        "question": question,
        "mode": "extractive",
        **body,
    }
    return await env.client.post("/api/v1/knowledge/query", json=payload, headers=tenant.headers)


POLICY = b"""# Customer refund policy

Refunds are issued within 14 days after the returned item arrives at our warehouse.
Store credit is available immediately for returns without a receipt.

## Card limits

Business accounts have a daily card limit of 5,000 EUR. Personal accounts have a daily card limit of 1,500 EUR.

## Office

The cafeteria serves vegetarian lunch every Wednesday.
"""
