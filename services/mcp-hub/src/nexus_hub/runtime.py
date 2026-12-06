"""Long-lived dependencies of the hub process (database, HTTP clients, encryption, MCP connector)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_hub.approvals import ApprovalClient
from nexus_hub.config import Settings
from nexus_hub.connector import Connector, McpConnector
from nexus_hub.db import async_sessions, create_async
from nexus_hub.secrets_box import SecretBox
from nexus_service.authz import ControlPlaneAuthorizer


@dataclass
class Runtime:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    authorizer: ControlPlaneAuthorizer
    approvals: ApprovalClient
    connector: Connector
    box: SecretBox


@asynccontextmanager
async def runtime(settings: Settings) -> AsyncIterator[Runtime]:
    engine = create_async(settings.async_database_url)
    http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0))
    service_token = settings.service_token.get_secret_value() if settings.service_token else ""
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
            approvals=ApprovalClient(
                http, base_url=settings.control_plane_url, service_token=service_token
            ),
            connector=McpConnector(settings),
            box=SecretBox(settings.encryption_key_bytes),
        )
    finally:
        await http.aclose()
        await engine.dispose()
