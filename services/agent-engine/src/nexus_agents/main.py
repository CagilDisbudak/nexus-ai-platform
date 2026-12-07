"""FastAPI application factory for the agent engine."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import anyio
import structlog
from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import delete, or_, select, text

from nexus_agents import __version__
from nexus_agents.api import executions, memory, registry
from nexus_agents.clients import UpstreamError
from nexus_agents.config import Settings, get_settings
from nexus_agents.executions import pending_approvals
from nexus_agents.factory import runtime
from nexus_agents.jobs import CeleryJobQueue, JobQueue, create_celery
from nexus_agents.metrics import METRICS
from nexus_agents.models import Execution, MemoryRecord, OutboxEvent
from nexus_agents.runtime import emit, lock, transition
from nexus_agents.state import AgentsState
from nexus_common.logging import configure_logging
from nexus_service.errors import install_exception_handlers
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability
from nexus_service.outbox import OutboxRelay

logger = structlog.get_logger("nexus.agents")
_SWEEP_SECONDS = 30.0


async def sweep(state: AgentsState) -> int:
    """Re-enqueue abandoned runs, time out stale queued or paused executions, and purge expired memory."""
    rt = state.rt
    now = datetime.now(UTC)
    stale = now - timedelta(seconds=rt.settings.stale_execution_seconds)
    requeued = 0
    async with rt.sessions() as session, session.begin():
        rows = await session.execute(
            select(Execution.id).where(
                Execution.depth == 0,
                or_(
                    Execution.status.in_(("RUNNING", "WAITING_FOR_TOOL", "RETRYING"))
                    & (Execution.heartbeat_at < stale),
                    (Execution.status == "QUEUED") & (Execution.updated_at < stale),
                ),
            )
        )
        ids = list(rows.scalars())
        overdue = list(
            (
                await session.execute(
                    select(Execution.id).where(
                        Execution.status.in_(("QUEUED", "PAUSED")), Execution.deadline_at < now
                    )
                )
            ).scalars()
        )
        for execution_id in overdue:
            row = await lock(session, execution_id)
            if row.status in {"QUEUED", "PAUSED"}:
                await transition(
                    session,
                    row,
                    "TIMED_OUT",
                    code="deadline_exceeded",
                    message="The execution exceeded its time limit before it could run.",
                )
        await session.execute(
            delete(MemoryRecord).where(
                MemoryRecord.expires_at.is_not(None), MemoryRecord.expires_at < now
            )
        )
    for execution_id in ids:
        if execution_id in overdue:
            continue
        await anyio.to_thread.run_sync(state.jobs.run, execution_id, "execution-sweeper")
        requeued += 1
    if requeued:
        logger.warning("executions_requeued", count=requeued)
    return requeued


async def poll_approvals(state: AgentsState) -> int:
    """Re-queue executions whose pending approvals were decided (or pause them if their delegation expired)."""
    rt = state.rt
    async with rt.sessions() as session:
        roots = list(
            (
                await session.execute(
                    select(Execution.id).where(
                        Execution.depth == 0, Execution.status == "WAITING_FOR_APPROVAL"
                    )
                )
            ).scalars()
        )
        waiting = {root: await pending_approvals(session, root) for root in roots}
    resumed = 0
    for root_id, approval_ids in waiting.items():
        decided = not approval_ids
        for approval_id in approval_ids:
            try:
                approval = await rt.control_plane.approval(approval_id)
            except UpstreamError as exc:
                if exc.status == 404:
                    decided = True  # gone: the run continues and the hub reports why
                continue
            if approval.get("status") != "pending":
                decided = True
        if not decided:
            continue
        async with rt.sessions() as session, session.begin():
            row = await lock(session, root_id)
            if row.status != "WAITING_FOR_APPROVAL":
                continue
            now = datetime.now(UTC)
            row.deadline_at += now - (row.approval_wait_started_at or now)
            row.approval_wait_started_at = None
            emit(session, row, "approval_decided", {"approvals": [str(a) for a in approval_ids]})
            if row.delegation_expires_at is None or row.delegation_expires_at < now + timedelta(
                seconds=60
            ):
                await transition(
                    session,
                    row,
                    "PAUSED",
                    code="resume_required",
                    message=(
                        "The approval was decided after the execution's delegation expired. Resume the "
                        "execution to continue."
                    ),
                )
                continue
            await transition(session, row, "QUEUED")
        await anyio.to_thread.run_sync(state.jobs.run, root_id, "approval-poller")
        resumed += 1
    return resumed


async def _approvals_forever(state: AgentsState, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await poll_approvals(state)
        except Exception as exc:  # noqa: BLE001 - the poller must survive transient failures
            logger.error("approval_poll_failed", error=type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=state.rt.settings.approval_poll_seconds)


async def _sweep_forever(state: AgentsState, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await sweep(state)
        except Exception as exc:  # noqa: BLE001 - the sweeper must survive transient failures
            logger.error("execution_sweep_failed", error=type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=_SWEEP_SECONDS)


health = APIRouter(include_in_schema=False)


@health.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def create_app(settings: Settings | None = None, *, jobs: JobQueue | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with runtime(settings, with_checkpointer=False) as rt:
            state = AgentsState(rt=rt, jobs=jobs or CeleryJobQueue(create_celery(settings)))
            app.state.agents = state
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
                tasks.append(
                    asyncio.create_task(_sweep_forever(state, stop), name="execution-sweeper")
                )
                tasks.append(
                    asyncio.create_task(_approvals_forever(state, stop), name="approval-poller")
                )
            tasks.append(asyncio.create_task(METRICS.run(rt.sessions, stop), name="db-metrics"))
            logger.info("agent_engine_started", version=__version__, background_tasks=len(tasks))
            try:
                yield
            finally:
                stop.set()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="NexusAI Agent Engine API",
        version=__version__,
        description=(
            "Versioned agents and skills, executions on LangGraph with checkpoints, live timelines (SSE), and "
            "long-term memory. Errors use RFC 9457 problem details."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/agents/docs",
        openapi_url="/api/v1/agents/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="agent-engine", version=__version__, environment=settings.environment
    )

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        try:
            async with app.state.agents.rt.sessions() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            return JSONResponse(
                {"status": "degraded", "checks": {"database": f"error: {type(exc).__name__}"}},
                status_code=503,
            )
        return JSONResponse({"status": "ok", "checks": {"database": "ok"}})

    # More specific prefixes first: /api/v1/agents/{agent_id} would otherwise capture them.
    for router in (
        health,
        executions.router,
        registry.skills_router,
        memory.router,
        registry.router,
    ):
        app.include_router(router)
    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)
