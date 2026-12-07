"""FastAPI application factory for the knowledge engine."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import anyio
import httpx
import structlog
from fastapi import FastAPI
from sqlalchemy import or_, select, update

from nexus_common.logging import configure_logging
from nexus_knowledge import __version__
from nexus_knowledge.answering import GatewayClient
from nexus_knowledge.api import (
    bases,
    documents,
    evaluations,
    health,
    playground,
    query,
    repositories,
)
from nexus_knowledge.code.indexing import stale_repository_versions
from nexus_knowledge.config import Settings, get_settings
from nexus_knowledge.db import async_sessions, create_async
from nexus_knowledge.evaluation.delegation import DelegationClient
from nexus_knowledge.graph_store import build_graph_searcher
from nexus_knowledge.ingestion import stale_versions
from nexus_knowledge.jobs import CeleryJobQueue, JobQueue, create_celery
from nexus_knowledge.lexical import build_lexical_searcher
from nexus_knowledge.metrics import METRICS
from nexus_knowledge.models import DocumentVersion, EvaluationRun, OutboxEvent, RepositoryVersion
from nexus_knowledge.state import KnowledgeState
from nexus_knowledge.storage import ObjectStore, build_object_store
from nexus_knowledge.vectors import VectorIndex, build_vector_index
from nexus_service.authz import ControlPlaneAuthorizer
from nexus_service.errors import install_exception_handlers
from nexus_service.middleware import RequestContextMiddleware
from nexus_service.observability import setup_observability
from nexus_service.outbox import OutboxRelay

logger = structlog.get_logger("nexus.knowledge")
_SWEEP_INTERVAL_SECONDS = 60.0


async def _requeue_stale(state: KnowledgeState, stop: asyncio.Event) -> None:
    """Re-enqueue document and repository versions whose job was lost (publish failure, broker loss) or
    whose worker died."""
    older_than = timedelta(seconds=state.settings.stale_ingestion_seconds)
    while not stop.is_set():
        try:
            async with state.sessions() as session, session.begin():
                ids = await session.run_sync(lambda sync: stale_versions(sync, older_than))
                if ids:
                    await session.execute(
                        update(DocumentVersion)
                        .where(DocumentVersion.id.in_(ids))
                        .values(stage="queued")
                    )
            for version_id in ids:
                await anyio.to_thread.run_sync(state.jobs.ingest, version_id, "stale-job-sweeper")
            if ids:
                logger.warning("stale_ingestion_requeued", versions=len(ids))
            async with state.sessions() as session, session.begin():
                repository_ids = await session.run_sync(
                    lambda sync: stale_repository_versions(sync, older_than)
                )
                if repository_ids:
                    await session.execute(
                        update(RepositoryVersion)
                        .where(RepositoryVersion.id.in_(repository_ids))
                        .values(stage="queued")
                    )
            for version_id in repository_ids:
                await anyio.to_thread.run_sync(
                    state.jobs.index_repository, version_id, "stale-job-sweeper"
                )
            if repository_ids:
                logger.warning("stale_repository_indexing_requeued", versions=len(repository_ids))
            cutoff = datetime.now(UTC) - older_than
            async with state.sessions() as session:
                run_ids = list(
                    (
                        await session.scalars(
                            select(EvaluationRun.id).where(
                                EvaluationRun.deleted_at.is_(None),
                                or_(
                                    (EvaluationRun.status == "running")
                                    & (EvaluationRun.heartbeat_at < cutoff),
                                    (EvaluationRun.status == "queued")
                                    & (EvaluationRun.updated_at < cutoff),
                                ),
                            )
                        )
                    ).all()
                )
            for run_id in run_ids:
                await anyio.to_thread.run_sync(state.jobs.evaluate, run_id, "stale-job-sweeper")
            if run_ids:
                logger.warning("stale_evaluation_runs_requeued", runs=len(run_ids))
        except Exception as exc:  # noqa: BLE001 - the sweeper must survive transient failures
            logger.error("stale_ingestion_sweep_failed", error=type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=_SWEEP_INTERVAL_SECONDS)


def create_app(
    settings: Settings | None = None,
    *,
    index: VectorIndex | None = None,
    store: ObjectStore | None = None,
    jobs: JobQueue | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_async(settings.async_database_url)
        http = httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0))
        service_token = settings.service_token.get_secret_value() if settings.service_token else ""
        object_store = store or build_object_store(settings)
        try:
            await anyio.to_thread.run_sync(object_store.ensure_ready)
        except Exception as exc:  # noqa: BLE001 - uploads report the outage; the service still starts
            logger.error("object_store_not_ready", error=str(exc))
        state = KnowledgeState(
            settings=settings,
            sessions=async_sessions(engine),
            http=http,
            authorizer=ControlPlaneAuthorizer(
                http,
                base_url=settings.control_plane_url,
                service_token=service_token,
                ttl_seconds=settings.authz_cache_ttl_seconds,
            ),
            index=index
            or build_vector_index(
                settings.qdrant_url,
                settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None,
            ),
            store=object_store,
            jobs=jobs or CeleryJobQueue(create_celery(settings)),
            gateway=GatewayClient(http, settings.llm_gateway_url),
            delegations=DelegationClient(
                http, control_plane_url=settings.control_plane_url, service_token=service_token
            ),
        )
        state.lexical = build_lexical_searcher(settings)
        state.graph = build_graph_searcher(settings)
        app.state.knowledge = state
        stop = asyncio.Event()
        tasks: list[asyncio.Task[None]] = []
        if settings.background_tasks_enabled and service_token:
            relay = OutboxRelay(
                state.sessions,
                OutboxEvent,
                http,
                control_plane_url=settings.control_plane_url,
                service_token=service_token,
                poll_seconds=settings.outbox_poll_seconds,
            )
            tasks.append(asyncio.create_task(relay.run(stop), name="outbox-relay"))
            tasks.append(
                asyncio.create_task(_requeue_stale(state, stop), name="stale-ingestion-sweeper")
            )
        tasks.append(asyncio.create_task(METRICS.run(state.sessions, stop), name="db-metrics"))
        logger.info("knowledge_engine_started", version=__version__, background_tasks=len(tasks))
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            for searcher in (state.lexical, state.graph):
                close = getattr(searcher, "close", None)
                if close is not None:
                    await close()
            await http.aclose()
            await engine.dispose()

    app = FastAPI(
        title="NexusAI Knowledge Engine API",
        version=__version__,
        description=(
            "Knowledge bases, document ingestion, questions answered with citations through selectable "
            "retrieval strategies, the RAG Playground, and code intelligence (repository indexing, code graph, "
            "change impact, semantic code search). Every query is scoped to the caller's organization and "
            "workspace. Errors use RFC 9457 problem details."
        ),
        lifespan=lifespan,
        docs_url="/api/v1/knowledge/docs",
        openapi_url="/api/v1/knowledge/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RequestContextMiddleware,
        trusted_proxy_count=settings.trusted_proxy_count,
        max_request_bytes=settings.max_request_bytes,
    )
    install_exception_handlers(app)
    setup_observability(
        app, service="knowledge-engine", version=__version__, environment=settings.environment
    )
    for router in (
        health.router,
        bases.router,
        documents.router,
        query.router,
        playground.router,
        evaluations.router,
        repositories.router,
    ):
        app.include_router(router)
    return app


def __getattr__(name: str) -> FastAPI:
    # `nexus_knowledge.main:app` for uvicorn, built lazily so importing this module has no side effects.
    if name == "app":
        return create_app()
    raise AttributeError(name)
