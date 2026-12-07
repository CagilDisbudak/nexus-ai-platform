"""FastAPI application of the sandbox runner, with the audit outbox relay and the sandbox reaper."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from nexus_common.logging import configure_logging
from nexus_sandbox import __version__, services
from nexus_sandbox.api import routes
from nexus_sandbox.config import Settings, get_settings
from nexus_sandbox.models import OutboxEvent
from nexus_sandbox.runtime import Runtime, runtime
from nexus_service.errors import install_exception_handlers
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability
from nexus_service.outbox import OutboxRelay

logger = structlog.get_logger("nexus.sandbox")
health = APIRouter(include_in_schema=False)


@health.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


async def _reap_forever(rt: Runtime, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            counts = await services.reap(rt)
            if any(counts.values()):
                logger.info("sandboxes_reaped", **counts)
        except Exception as exc:  # noqa: BLE001 - the reaper must survive transient failures
            logger.warning("reaper_failed", error=str(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=rt.settings.reaper_interval_seconds)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with runtime(settings) as rt:
            app.state.sandbox = rt
            stop = asyncio.Event()
            tasks: list[asyncio.Task[None]] = []
            service_token = (
                settings.service_token.get_secret_value() if settings.service_token else ""
            )
            if settings.background_tasks_enabled:
                tasks.append(asyncio.create_task(_reap_forever(rt, stop), name="sandbox-reaper"))
                if service_token:
                    relay = OutboxRelay(
                        rt.sessions,
                        OutboxEvent,
                        rt.http,
                        control_plane_url=settings.control_plane_url,
                        service_token=service_token,
                        poll_seconds=settings.outbox_poll_seconds,
                    )
                    tasks.append(asyncio.create_task(relay.run(stop), name="outbox-relay"))
            logger.info("sandbox_runner_started", version=__version__, background_tasks=len(tasks))
            try:
                yield
            finally:
                stop.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="NexusAI Sandbox Runner API",
        version=__version__,
        description=(
            "Ephemeral, isolated sandboxes for agent code changes: repository snapshots, file edits, patches, and "
            "allowlisted commands (tests, security scan, diff, commit) with parsed results. Tool output is "
            "untrusted text. Errors use RFC 9457 problem details."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/sandboxes/docs",
        openapi_url="/api/v1/sandboxes/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="sandbox-runner", version=__version__, environment=settings.environment
    )

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        rt: Runtime = app.state.sandbox
        checks: dict[str, str] = {}
        try:
            async with rt.sessions() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            checks["database"] = f"error: {type(exc).__name__}"
        try:
            await asyncio.wait_for(rt.backend.ping(), timeout=5)
            checks["docker"] = "ok"
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            checks["docker"] = f"error: {type(exc).__name__}"
        healthy = all(value == "ok" for value in checks.values())
        return JSONResponse(
            {"status": "ok" if healthy else "degraded", "checks": checks},
            status_code=200 if healthy else 503,
        )

    app.include_router(health)
    app.include_router(routes.router)
    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)
