"""Building a `Runtime` (database, HTTP clients, encryption, optional LangGraph checkpointer)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from nexus_agents.clients import (
    CodeClient,
    ControlPlaneClient,
    GatewayClient,
    HubClient,
    KnowledgeClient,
    SandboxClient,
)
from nexus_agents.config import Settings
from nexus_agents.db import async_sessions, create_async
from nexus_agents.runtime import Runtime
from nexus_agents.secrets_box import SecretBox
from nexus_service.authz import ControlPlaneAuthorizer


@asynccontextmanager
async def checkpointer_pool(settings: Settings) -> AsyncIterator[AsyncPostgresSaver]:
    async with AsyncConnectionPool(
        settings.checkpoint_database_url,
        min_size=1,
        max_size=5,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c timezone=UTC",
            "application_name": "nexus-agents-checkpoints",
        },
    ) as pool:
        yield AsyncPostgresSaver(pool)  # type: ignore[arg-type]


@asynccontextmanager
async def runtime(settings: Settings, *, with_checkpointer: bool) -> AsyncIterator[Runtime]:
    engine = create_async(settings.async_database_url)
    http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0))
    service_token = settings.service_token.get_secret_value() if settings.service_token else ""
    rt = Runtime(
        settings=settings,
        sessions=async_sessions(engine),
        http=http,
        control_plane=ControlPlaneClient(
            http, base_url=settings.control_plane_url, service_token=service_token
        ),
        authorizer=ControlPlaneAuthorizer(
            http,
            base_url=settings.control_plane_url,
            service_token=service_token,
            # Tool calls must see revocations promptly, so worker-side decisions are cached briefly.
            ttl_seconds=min(settings.authz_cache_ttl_seconds, 10.0),
        ),
        gateway=GatewayClient(http, settings.llm_gateway_url),
        knowledge=KnowledgeClient(http, settings.knowledge_url),
        hub=HubClient(http, settings.hub_url),
        code=CodeClient(http, settings.knowledge_url),
        sandboxes=SandboxClient(http, settings.sandbox_url),
        box=SecretBox(settings.encryption_key_bytes),
    )
    try:
        if with_checkpointer:
            async with checkpointer_pool(settings) as saver:
                rt.checkpointer = saver
                yield rt
        else:
            yield rt
    finally:
        await http.aclose()
        await engine.dispose()
