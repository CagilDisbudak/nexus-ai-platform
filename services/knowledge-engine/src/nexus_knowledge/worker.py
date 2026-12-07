"""Celery worker entry point: ``celery -A nexus_knowledge.worker worker -Q knowledge.ingest``.

Tasks build their dependencies once per worker process (database engine, object store, Qdrant client,
embedding model) and run the idempotent pipeline functions from `ingestion` (documents) and
`code.indexing` (repositories).
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

import anyio
import httpx
import structlog
from celery import Task
from celery.exceptions import Reject

from nexus_common.logging import configure_logging
from nexus_knowledge.answering import GatewayClient
from nexus_knowledge.code.indexing import index_repository_version, purge_repository
from nexus_knowledge.config import get_settings
from nexus_knowledge.db import async_sessions, create_async, create_sync, sync_sessions
from nexus_knowledge.evaluation.runner import RunnerDeps, execute_run
from nexus_knowledge.graph_store import GraphIndexError, build_graph_store
from nexus_knowledge.ingestion import (
    IngestionDeps,
    ingest_version,
    purge_document,
    purge_knowledge_base,
)
from nexus_knowledge.jobs import (
    EVALUATE_TASK,
    INDEX_REPOSITORY_TASK,
    INGEST_QUEUE,
    INGEST_TASK,
    PURGE_DOCUMENT_TASK,
    PURGE_KNOWLEDGE_BASE_TASK,
    PURGE_REPOSITORY_TASK,
    create_celery,
    retry_delay,
)
from nexus_knowledge.lexical import LexicalIndexError, build_lexical_index
from nexus_knowledge.retrieval.searchers import open_searchers
from nexus_knowledge.storage import ObjectStoreError, build_object_store
from nexus_knowledge.vectors import VectorIndexError, build_vector_index
from nexus_service.authz import ControlPlaneAuthorizer
from nexus_service.context import RequestContext, reset_request_context, set_request_context
from nexus_service.observability import setup_worker_tracing

logger = structlog.get_logger("nexus.worker")
settings = get_settings()
configure_logging(level=settings.log_level, fmt=settings.log_format)
setup_worker_tracing("knowledge-worker", environment=settings.environment)
app = create_celery(settings)
_MAX_PURGE_RETRIES = 8


@lru_cache(maxsize=1)
def dependencies() -> IngestionDeps:
    store = build_object_store(settings)
    store.ensure_ready()
    return IngestionDeps(
        settings=settings,
        sessions=sync_sessions(create_sync(settings.sync_database_url)),
        store=store,
        index=build_vector_index(
            settings.qdrant_url,
            settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None,
        ),
        lexical=build_lexical_index(settings),
        graph=build_graph_store(settings),
    )


def _run_versioned(
    task: Task[Any, Any], function: Any, version_id: str, correlation_id: str
) -> str:
    token = set_request_context(RequestContext(correlation_id=correlation_id))
    try:
        with structlog.contextvars.bound_contextvars(
            correlation_id=correlation_id, version_id=version_id
        ):
            outcome = str(function(dependencies(), uuid.UUID(version_id)))
    finally:
        reset_request_context(token)
    if outcome == "retry":
        raise task.retry(countdown=retry_delay(task.request.retries))
    return outcome


@app.task(name=INGEST_TASK, bind=True, max_retries=None)
def ingest_version_task(
    self: Task[Any, Any], version_id: str, correlation_id: str = "system"
) -> str:
    return _run_versioned(self, ingest_version, version_id, correlation_id)


@app.task(name=INDEX_REPOSITORY_TASK, bind=True, max_retries=None)
def index_repository_task(
    self: Task[Any, Any], version_id: str, correlation_id: str = "system"
) -> str:
    return _run_versioned(self, index_repository_version, version_id, correlation_id)


def _purge(task: Task[Any, Any], function: Any, identifier: str) -> bool:
    try:
        return bool(function(dependencies(), uuid.UUID(identifier)))
    except (ObjectStoreError, VectorIndexError, LexicalIndexError, GraphIndexError) as exc:
        if task.request.retries >= _MAX_PURGE_RETRIES:
            logger.error("purge_abandoned", id=identifier, error=str(exc))
            raise Reject(str(exc), requeue=False) from exc  # dead-lettered for inspection
        raise task.retry(countdown=retry_delay(task.request.retries)) from exc


@app.task(name=PURGE_DOCUMENT_TASK, bind=True, max_retries=None)
def purge_document_task(self: Task[Any, Any], document_id: str) -> bool:
    return _purge(self, purge_document, document_id)


@app.task(name=PURGE_KNOWLEDGE_BASE_TASK, bind=True, max_retries=None)
def purge_knowledge_base_task(self: Task[Any, Any], knowledge_base_id: str) -> bool:
    return _purge(self, purge_knowledge_base, knowledge_base_id)


@app.task(name=PURGE_REPOSITORY_TASK, bind=True, max_retries=None)
def purge_repository_task(self: Task[Any, Any], repository_id: str) -> bool:
    return _purge(self, purge_repository, repository_id)


async def _evaluate(run_id: uuid.UUID) -> str:
    """One evaluation task: its own async engine, HTTP client, and index searchers, closed afterwards."""
    engine = create_async(settings.async_database_url)
    async with (
        httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(30.0)) as http,
        open_searchers(settings) as (lexical, graph),
    ):
        deps = RunnerDeps(
            settings=settings,
            sessions=async_sessions(engine),
            index=dependencies().index,
            gateway=GatewayClient(http, settings.llm_gateway_url),
            authorizer=ControlPlaneAuthorizer(
                http,
                base_url=settings.control_plane_url,
                service_token=settings.service_token.get_secret_value()
                if settings.service_token
                else "",
                ttl_seconds=0,
            ),
            lexical=lexical,
            graph=graph,
        )
        try:
            return await execute_run(deps, run_id)
        finally:
            await engine.dispose()


@app.task(name=EVALUATE_TASK, bind=True, max_retries=None)
def evaluate_task(self: Task[Any, Any], run_id: str, correlation_id: str = "system") -> str:
    token = set_request_context(RequestContext(correlation_id=correlation_id))
    try:
        with structlog.contextvars.bound_contextvars(correlation_id=correlation_id, run_id=run_id):
            outcome = anyio.run(_evaluate, uuid.UUID(run_id))
    finally:
        reset_request_context(token)
    if outcome == "retry":
        raise self.retry(countdown=retry_delay(self.request.retries))
    if outcome == "continue":
        app.send_task(EVALUATE_TASK, args=[run_id, correlation_id], queue=INGEST_QUEUE)
    return outcome
