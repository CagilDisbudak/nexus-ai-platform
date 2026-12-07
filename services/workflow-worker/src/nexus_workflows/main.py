"""FastAPI application of the workflow worker: job polling, the approval sweep, the Kafka consumer, the audit outbox
relay, and the dead-letter API (DIST-006)."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from nexus_common.logging import configure_logging
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import (
    ProblemError,
    install_exception_handlers,
    not_found,
    permission_denied,
)
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability
from nexus_service.outbox import OutboxRelay
from nexus_workflows import __version__, events
from nexus_workflows.config import Settings, get_settings
from nexus_workflows.metrics import METRICS
from nexus_workflows.models import DeadLetter, OutboxEvent
from nexus_workflows.runtime import Runtime, runtime

logger = structlog.get_logger("nexus.workflows")
MANAGE = "workflow:manage"
health = APIRouter(include_in_schema=False)
router = APIRouter(prefix="/api/v1/workflow-dead-letters", tags=["dead letters"])


@health.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


class DeadLetterOut(BaseModel):
    id: uuid.UUID
    source: str
    topic: str
    key: str
    workspace_id: uuid.UUID | None
    payload: dict[str, Any]
    reason: str
    history: list[dict[str, Any]]
    status: str
    resolved_by: str | None
    resolved_at: datetime | None
    created_at: datetime


class ReplayOut(BaseModel):
    outcome: Literal["replayed", "already_processed", "failed"]
    dead_letter: DeadLetterOut


def _out(letter: DeadLetter) -> DeadLetterOut:
    return DeadLetterOut.model_validate(letter, from_attributes=True)


def _rt(request: Request) -> Runtime:
    rt: Runtime = request.app.state.workflows
    return rt


async def _authorize(request: Request, workspace_id: uuid.UUID) -> AuthContext:
    auth = await _rt(request).authorizer.authorize(
        extract_credential(request), organization_id=None, workspace_id=workspace_id
    )
    if auth.workspace_id != workspace_id:
        raise not_found()
    if not auth.has(MANAGE):
        raise permission_denied(MANAGE)
    return auth


async def _letter(request: Request, dead_letter_id: uuid.UUID) -> tuple[DeadLetter, AuthContext]:
    """The dead letter, after checking `workflow:manage` in its own workspace (404 when it has none)."""
    async with _rt(request).sessions() as session:
        letter = await session.get(DeadLetter, dead_letter_id)
    if letter is None or letter.workspace_id is None:
        raise not_found()
    auth = await _authorize(request, letter.workspace_id)
    if letter.organization_id is not None and auth.organization_id != letter.organization_id:
        raise not_found()
    return letter, auth


async def _reload(rt: Runtime, dead_letter_id: uuid.UUID) -> DeadLetter:
    async with rt.sessions() as session:
        letter = await session.get(DeadLetter, dead_letter_id)
    if letter is None:
        raise not_found()
    return letter


@router.get("", response_model=list[DeadLetterOut])
async def list_dead_letters(
    request: Request,
    workspace_id: Annotated[uuid.UUID, Query()],
    status: Annotated[Literal["open", "replayed", "discarded"] | None, Query()] = None,
) -> list[DeadLetterOut]:
    """The workspace's most recent dead letters (up to 200), newest first. Requires `workflow:manage`."""
    await _authorize(request, workspace_id)
    return [
        _out(letter) for letter in await events.letters(_rt(request).sessions, workspace_id, status)
    ]


@router.post("/{dead_letter_id}/replay", response_model=ReplayOut)
async def replay_dead_letter(request: Request, dead_letter_id: uuid.UUID) -> ReplayOut:
    """Apply the stored event once more. An event that was processed in the meantime is discarded instead."""
    letter, auth = await _letter(request, dead_letter_id)
    if letter.status != "open":
        raise ProblemError(
            409, "dead_letter_closed", "The dead letter was already replayed or discarded."
        )
    rt = _rt(request)
    try:
        outcome = await events.replay(rt.engine, rt.sessions, letter, auth)
    except ValueError as exc:
        raise ProblemError(409, "not_replayable", str(exc)) from exc
    refreshed = await _reload(rt, dead_letter_id)
    return ReplayOut(outcome=outcome, dead_letter=_out(refreshed))  # type: ignore[arg-type]


@router.post("/{dead_letter_id}/discard", response_model=DeadLetterOut)
async def discard_dead_letter(request: Request, dead_letter_id: uuid.UUID) -> DeadLetterOut:
    """Close the dead letter without applying it (audited)."""
    letter, auth = await _letter(request, dead_letter_id)
    rt = _rt(request)
    if not await events.resolve(rt.sessions, letter, "discarded", auth):
        raise ProblemError(
            409, "dead_letter_closed", "The dead letter was already replayed or discarded."
        )
    refreshed = await _reload(rt, dead_letter_id)
    return _out(refreshed)


async def _loop(
    name: str, step: Callable[[], Awaitable[int]], idle_seconds: float, stop: asyncio.Event
) -> None:
    """Run `step` until `stop`; sleep only when it found nothing to do. Failures are logged and retried."""
    while not stop.is_set():
        busy = 0
        try:
            busy = await step()
        except Exception as exc:  # noqa: BLE001 - background loops must survive transient failures
            logger.warning("background_step_failed", loop=name, error=repr(exc)[:300])
        if not busy:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=idle_seconds)


async def _consume_forever(rt: Runtime, stop: asyncio.Event) -> None:
    settings = rt.settings
    if not settings.kafka_bootstrap:
        return
    while not stop.is_set():
        try:
            await events.consume(
                rt.engine,
                rt.sessions,
                settings.kafka_bootstrap,
                settings.kafka_group,
                settings.kafka_max_attempts,
                stop,
            )
        except Exception as exc:  # noqa: BLE001 - reconnect after broker outages
            logger.warning("kafka_consumer_failed", error=repr(exc)[:300])
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=5)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with runtime(settings) as rt:
            app.state.workflows = rt
            stop = asyncio.Event()
            tasks: list[asyncio.Task[None]] = []
            if settings.worker_enabled:
                tasks.append(
                    asyncio.create_task(
                        _loop("jobs", rt.engine.poll_once, settings.poll_seconds, stop),
                        name="job-poller",
                    )
                )
                tasks.append(
                    asyncio.create_task(
                        _loop(
                            "approvals",
                            rt.engine.sweep_approvals,
                            settings.approval_sweep_seconds,
                            stop,
                        ),
                        name="approval-sweep",
                    )
                )
                tasks.append(asyncio.create_task(_consume_forever(rt, stop), name="kafka-consumer"))
                tasks.append(asyncio.create_task(METRICS.run(rt.sessions, stop), name="db-metrics"))
                if settings.service_token:
                    relay = OutboxRelay(
                        rt.sessions,
                        OutboxEvent,
                        rt.http,
                        control_plane_url=settings.control_plane_url,
                        service_token=settings.service_token.get_secret_value(),
                        poll_seconds=settings.outbox_poll_seconds,
                    )
                    tasks.append(asyncio.create_task(relay.run(stop), name="outbox-relay"))
            logger.info(
                "workflow_worker_started",
                version=__version__,
                background_tasks=len(tasks),
                kafka=bool(settings.kafka_bootstrap),
            )
            try:
                yield
            finally:
                stop.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="NexusAI Workflow Worker API",
        version=__version__,
        description=(
            "Executes the work nodes of NexusAI workflows (Flowable external jobs) and exposes dead letters for "
            "inspection and authorized replay. Errors use RFC 9457 problem details."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/workflow-dead-letters/docs",
        openapi_url="/api/v1/workflow-dead-letters/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="workflow-worker", version=__version__, environment=settings.environment
    )

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        rt: Runtime = app.state.workflows
        checks: dict[str, str] = {}
        try:
            async with rt.sessions() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            checks["database"] = f"error: {type(exc).__name__}"
        try:
            response = await rt.http.get(
                f"{settings.bridge_url.rstrip('/')}/actuator/health", timeout=5
            )
            checks["workflow_bridge"] = (
                "ok" if response.status_code == 200 else f"error: {response.status_code}"
            )
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            checks["workflow_bridge"] = f"error: {type(exc).__name__}"
        healthy = all(value == "ok" for value in checks.values())
        return JSONResponse(
            {"status": "ok" if healthy else "degraded", "checks": checks},
            status_code=200 if healthy else 503,
        )

    app.include_router(health)
    app.include_router(router)
    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)
