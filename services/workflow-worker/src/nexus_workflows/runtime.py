"""Long-lived dependencies of the worker process: database, HTTP clients, the authorizer, and the engine."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_service.authz import ControlPlaneAuthorizer
from nexus_workflows.clients import ControlPlane, Flowable, Services
from nexus_workflows.config import Settings
from nexus_workflows.db import async_sessions, create_async
from nexus_workflows.engine import Engine


@dataclass
class Runtime:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    authorizer: ControlPlaneAuthorizer
    engine: Engine


def _secret(value: object) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else ""


def service_urls(settings: Settings) -> dict[str, str]:
    return {
        "gateway": settings.llm_gateway_url,
        "agents": settings.agents_url,
        "knowledge": settings.knowledge_url,
        "hub": settings.hub_url,
        "sandbox": settings.sandbox_url,
    }


@asynccontextmanager
async def runtime(settings: Settings) -> AsyncIterator[Runtime]:
    database = create_async(settings.async_database_url)
    http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(60.0))
    sessions = async_sessions(database)
    service_token = _secret(settings.service_token)
    try:
        yield Runtime(
            settings=settings,
            sessions=sessions,
            http=http,
            authorizer=ControlPlaneAuthorizer(
                http,
                base_url=settings.control_plane_url,
                service_token=service_token,
                ttl_seconds=settings.authz_cache_ttl_seconds,
            ),
            engine=Engine(
                settings=settings,
                sessions=sessions,
                flowable=Flowable(
                    http,
                    base_url=settings.bridge_url,
                    token=_secret(settings.bridge_token),
                    worker_id=settings.worker_id,
                ),
                control_plane=ControlPlane(
                    http, base_url=settings.control_plane_url, token=service_token
                ),
                services=Services(http, service_urls(settings)),
            ),
        )
    finally:
        await http.aclose()
        await database.dispose()
