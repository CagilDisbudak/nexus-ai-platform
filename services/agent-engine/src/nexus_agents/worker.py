"""Celery worker entry point: ``celery -A nexus_agents.worker worker -Q agents.execute``."""

from __future__ import annotations

import asyncio
import uuid

import structlog

from nexus_agents.config import get_settings
from nexus_agents.engine import run_execution
from nexus_agents.factory import runtime
from nexus_agents.jobs import RUN_TASK, create_celery
from nexus_common.logging import configure_logging
from nexus_common.telemetry import execution_trace, tracer
from nexus_service.context import RequestContext, reset_request_context, set_request_context
from nexus_service.observability import setup_worker_tracing

logger = structlog.get_logger("nexus.agents.worker")
settings = get_settings()
configure_logging(level=settings.log_level, fmt=settings.log_format)
setup_worker_tracing("agent-worker", environment=settings.environment)
app = create_celery(settings)


async def _run(execution_id: uuid.UUID) -> str | None:
    async with runtime(settings, with_checkpointer=True) as rt:
        return await run_execution(rt, execution_id)


@app.task(name=RUN_TASK)
def run_execution_task(execution_id: str, correlation_id: str = "system") -> str | None:
    token = set_request_context(RequestContext(correlation_id=correlation_id))
    try:
        # Every task of one execution (first run, resumes after approvals, retries) joins the trace whose ID is
        # the execution's UUID (OBS-006).
        with (
            structlog.contextvars.bound_contextvars(
                correlation_id=correlation_id, execution_id=execution_id
            ),
            execution_trace(uuid.UUID(execution_id)),
            tracer("nexus.agents").start_as_current_span(
                "agent.execution.run",
                attributes={
                    "nexus.execution_id": execution_id,
                    "nexus.correlation_id": correlation_id,
                    "langfuse.session.id": execution_id,
                },
            ) as span,
        ):
            outcome = asyncio.run(_run(uuid.UUID(execution_id)))
            span.set_attribute("nexus.execution.outcome", str(outcome))
            logger.info("execution_run_finished", outcome=outcome)
            return outcome
    finally:
        reset_request_context(token)
