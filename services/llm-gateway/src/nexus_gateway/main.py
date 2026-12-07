"""FastAPI application factory for the LLM gateway."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import structlog
from fastapi import FastAPI

from nexus_common.logging import configure_logging
from nexus_gateway import __version__, budgets
from nexus_gateway.api import budgets as budget_routes
from nexus_gateway.api import chat, health, models, providers
from nexus_gateway.audit import OutboxRelay
from nexus_gateway.config import Settings, get_settings
from nexus_gateway.db import create_engine, create_sessionmaker
from nexus_gateway.resilience import CircuitBreakerRegistry
from nexus_gateway.security.crypto import CredentialCipher
from nexus_gateway.service import GatewayState
from nexus_service.authz import ControlPlaneAuthorizer
from nexus_service.errors import install_exception_handlers
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability

logger = structlog.get_logger("nexus.gateway")
_SWEEP_INTERVAL_SECONDS = 60.0


async def _sweep_reservations(state: GatewayState, stop: asyncio.Event) -> None:
    ttl = timedelta(seconds=state.settings.reservation_ttl_seconds)
    while not stop.is_set():
        try:
            async with state.sessions() as session, session.begin():
                released = await budgets.sweep_stale_reservations(session, older_than=ttl)
            if released:
                logger.warning("stale_reservations_released", requests=released)
        except Exception as exc:  # noqa: BLE001 - the sweeper must survive transient database errors
            logger.error("reservation_sweep_failed", error=type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=_SWEEP_INTERVAL_SECONDS)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.async_database_url)
        http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0))
        service_token = settings.service_token.get_secret_value() if settings.service_token else ""
        state = GatewayState(
            settings=settings,
            sessions=create_sessionmaker(engine),
            http=http,
            authorizer=ControlPlaneAuthorizer(
                http,
                base_url=settings.control_plane_url,
                service_token=service_token,
                ttl_seconds=settings.authz_cache_ttl_seconds,
            ),
            cipher=CredentialCipher(settings.encryption_key_bytes),
            breakers=CircuitBreakerRegistry(
                failure_threshold=settings.circuit_failure_threshold,
                reset_seconds=settings.circuit_reset_seconds,
            ),
        )
        app.state.gateway = state
        stop = asyncio.Event()
        tasks: list[asyncio.Task[None]] = []
        if settings.background_tasks_enabled and service_token:
            relay = OutboxRelay(
                state.sessions,
                http,
                control_plane_url=settings.control_plane_url,
                service_token=service_token,
                poll_seconds=settings.outbox_poll_seconds,
            )
            tasks.append(asyncio.create_task(relay.run(stop), name="outbox-relay"))
            tasks.append(
                asyncio.create_task(_sweep_reservations(state, stop), name="reservation-sweeper")
            )
        logger.info("gateway_started", version=__version__, background_tasks=len(tasks))
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            await http.aclose()
            await engine.dispose()

    app = FastAPI(
        title="NexusAI LLM Gateway API",
        version=__version__,
        description=(
            "Provider configuration, routing, budgets, usage, and chat completions. Errors use RFC 9457 problem "
            "details. Responses from the deterministic provider are labeled `simulated`."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/llm/docs",
        openapi_url="/api/v1/llm/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="llm-gateway", version=__version__, environment=settings.environment
    )
    for router in (
        health.router,
        providers.router,
        models.router,
        budget_routes.router,
        chat.router,
    ):
        app.include_router(router)
    return app


app = create_app()
