"""FastAPI application of the MCP hub, with the audit outbox relay and periodic server health checks."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from nexus_common.logging import configure_logging
from nexus_hub import __version__, services
from nexus_hub.api import routes
from nexus_hub.config import Settings, get_settings
from nexus_hub.connector import Connector
from nexus_hub.metrics import METRICS
from nexus_hub.models import McpServer, OutboxEvent
from nexus_hub.runtime import Runtime, runtime
from nexus_service.errors import ProblemError, install_exception_handlers
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability
from nexus_service.outbox import OutboxRelay

logger = structlog.get_logger("nexus.hub")
health = APIRouter(include_in_schema=False)


@health.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


async def check_servers(rt: Runtime) -> int:
    """Ping every enabled server once; the result is stored as the server's health."""
    async with rt.sessions() as session:
        ids = list(
            await session.scalars(
                select(McpServer.id).where(
                    McpServer.deleted_at.is_(None), McpServer.enabled.is_(True)
                )
            )
        )
    for server_id in ids:
        with contextlib.suppress(ProblemError):
            await services.check_health(rt, server_id)
    return len(ids)


async def _health_forever(rt: Runtime, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await check_servers(rt)
        except Exception as exc:  # noqa: BLE001 - the checker must survive transient failures
            logger.warning("health_check_failed", error=str(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=rt.settings.health_interval_seconds)


def create_app(settings: Settings | None = None, *, connector: Connector | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with runtime(settings) as rt:
            if connector is not None:
                rt.connector = connector
            app.state.hub = rt
            stop = asyncio.Event()
            tasks: list[asyncio.Task[None]] = []
            service_token = (
                settings.service_token.get_secret_value() if settings.service_token else ""
            )
            if settings.background_tasks_enabled and service_token:
                relay = OutboxRelay(
                    rt.sessions,
                    OutboxEvent,
                    rt.http,
                    control_plane_url=settings.control_plane_url,
                    service_token=service_token,
                    poll_seconds=settings.outbox_poll_seconds,
                )
                tasks.append(asyncio.create_task(relay.run(stop), name="outbox-relay"))
                tasks.append(asyncio.create_task(_health_forever(rt, stop), name="health-checks"))
            tasks.append(asyncio.create_task(METRICS.run(rt.sessions, stop), name="db-metrics"))
            logger.info("mcp_hub_started", version=__version__, background_tasks=len(tasks))
            try:
                yield
            finally:
                stop.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="NexusAI MCP Hub API",
        version=__version__,
        description=(
            "MCP server registry, tool discovery, risk policies, approvals for sensitive actions, and audited tool "
            "calls. Errors use RFC 9457 problem details."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/integrations/docs",
        openapi_url="/api/v1/integrations/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="mcp-hub", version=__version__, environment=settings.environment
    )

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        try:
            async with app.state.hub.sessions() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            return JSONResponse(
                {"status": "degraded", "checks": {"database": f"error: {type(exc).__name__}"}},
                status_code=503,
            )
        return JSONResponse({"status": "ok", "checks": {"database": "ok"}})

    app.include_router(health)
    app.include_router(routes.router)
    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)
