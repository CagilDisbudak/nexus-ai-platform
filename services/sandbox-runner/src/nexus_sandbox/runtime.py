"""Long-lived dependencies of the runner process (database, HTTP clients, Docker backend, per-sandbox locks)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_sandbox.backend import DockerBackend
from nexus_sandbox.config import Settings
from nexus_sandbox.db import async_sessions, create_async
from nexus_sandbox.knowledge import KnowledgeClient
from nexus_service.authz import ControlPlaneAuthorizer


@dataclass
class Runtime:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    authorizer: ControlPlaneAuthorizer
    knowledge: KnowledgeClient
    backend: DockerBackend
    # Serializes state-changing operations per sandbox (git index, files). One runner replica per Docker host.
    locks: dict[uuid.UUID, asyncio.Lock] = field(default_factory=dict)

    def lock(self, sandbox_id: uuid.UUID) -> asyncio.Lock:
        return self.locks.setdefault(sandbox_id, asyncio.Lock())

    def forget(self, sandbox_id: uuid.UUID) -> None:
        lock = self.locks.get(sandbox_id)
        if lock is not None and not lock.locked():
            self.locks.pop(sandbox_id, None)


@asynccontextmanager
async def runtime(settings: Settings) -> AsyncIterator[Runtime]:
    engine = create_async(settings.async_database_url)
    http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0))
    service_token = settings.service_token.get_secret_value() if settings.service_token else ""
    backend = DockerBackend(settings)
    try:
        yield Runtime(
            settings=settings,
            sessions=async_sessions(engine),
            http=http,
            authorizer=ControlPlaneAuthorizer(
                http,
                base_url=settings.control_plane_url,
                service_token=service_token,
                ttl_seconds=settings.authz_cache_ttl_seconds,
            ),
            knowledge=KnowledgeClient(
                http, base_url=settings.knowledge_url, max_bytes=settings.max_archive_bytes
            ),
            backend=backend,
        )
    finally:
        backend.close()
        await http.aclose()
        await engine.dispose()
