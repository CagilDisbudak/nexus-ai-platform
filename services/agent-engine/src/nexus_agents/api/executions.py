"""Executions: submit, inspect, stream the timeline (SSE), cancel, pause, resume, retry."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents import lifecycle
from nexus_agents.api.deps import EXECUTE, READ, audit, authorize, get_session, get_state, owned
from nexus_agents.executions import cancel, requeue, submit
from nexus_agents.models import (
    Agent,
    AgentVersion,
    Artifact,
    Execution,
    ExecutionEvent,
    ToolInvocation,
)
from nexus_agents.schemas import (
    ArtifactOut,
    EventOut,
    ExecutionCreate,
    ExecutionDetail,
    ExecutionPage,
    ExecutionSummary,
    ToolInvocationOut,
)
from nexus_service.authz import extract_credential
from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/agents/executions", tags=["executions"])
Session = Annotated[AsyncSession, Depends(get_session)]
_POLL_SECONDS = 0.5
_KEEPALIVE_SECONDS = 15.0


async def summary(session: AsyncSession, execution: Execution) -> ExecutionSummary:
    agent = await session.get(Agent, execution.agent_id)
    version = await session.get(AgentVersion, execution.agent_version_id)
    assert agent is not None  # noqa: S101 - foreign keys
    assert version is not None  # noqa: S101
    return ExecutionSummary(
        id=execution.id,
        agent_id=agent.id,
        agent_key=agent.key,
        agent_version=version.version,
        parent_execution_id=execution.parent_execution_id,
        root_execution_id=execution.root_execution_id,
        depth=execution.depth,
        status=execution.status,  # type: ignore[arg-type]
        task=execution.task,
        output=execution.output,
        error_code=execution.error_code,
        error_message=execution.error_message,
        iterations=execution.iterations,
        attempts=execution.attempts,
        tokens_used=execution.tokens_used,
        cost_usd=execution.cost_usd,
        token_budget=execution.token_budget,
        cost_budget_usd=execution.cost_budget_usd,
        deadline_at=execution.deadline_at,
        requested_by=execution.requested_by,
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
    )


async def _enqueue(request: Request, execution_id: uuid.UUID) -> None:
    await anyio.to_thread.run_sync(
        get_state(request).jobs.run, execution_id, get_request_context().correlation_id
    )


@router.post("", response_model=ExecutionSummary, status_code=201)
async def create_execution(
    request: Request,
    response: Response,
    session: Session,
    body: ExecutionCreate,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=255)
    ] = None,
) -> ExecutionSummary:
    auth = await authorize(request, EXECUTE, workspace_id=body.workspace_id)
    execution, created = await submit(
        get_state(request).rt,
        session,
        auth,
        extract_credential(request),
        agent_key=body.agent,
        task=body.task,
        version_number=body.version,
        idempotency_key=idempotency_key,
        body=body.model_dump(mode="json"),
    )
    if created:
        await _enqueue(request, execution.id)
    else:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
    return await summary(session, execution)


@router.get("", response_model=ExecutionPage)
async def list_executions(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    status: str | None = Query(default=None, max_length=24),
    agent_id: uuid.UUID | None = None,
    include_children: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ExecutionPage:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    query = select(Execution).where(
        Execution.organization_id == auth.organization_id, Execution.workspace_id == workspace_id
    )
    if not include_children:
        query = query.where(Execution.depth == 0)
    if status:
        query = query.where(Execution.status == status)
    if agent_id:
        query = query.where(Execution.agent_id == agent_id)
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.execute(
        query.order_by(Execution.created_at.desc()).limit(limit).offset(offset)
    )
    return ExecutionPage(count=count, results=[await summary(session, e) for e in rows.scalars()])


@router.get("/{execution_id}", response_model=ExecutionDetail)
async def get_execution(
    request: Request, session: Session, execution_id: uuid.UUID
) -> ExecutionDetail:
    execution, _ = await owned(request, session, Execution, execution_id, READ)
    children = list(
        (
            await session.execute(
                select(Execution)
                .where(Execution.parent_execution_id == execution.id)
                .order_by(Execution.created_at)
            )
        ).scalars()
    )
    tools = list(
        (
            await session.execute(
                select(ToolInvocation)
                .where(ToolInvocation.execution_id == execution.id)
                .order_by(ToolInvocation.started_at)
            )
        ).scalars()
    )
    artifacts = list(
        (
            await session.execute(
                select(Artifact)
                .where(Artifact.execution_id.in_([execution.id, *[c.id for c in children]]))
                .order_by(Artifact.created_at)
            )
        ).scalars()
    )
    base = await summary(session, execution)
    return ExecutionDetail(
        **base.model_dump(),
        children=[await summary(session, c) for c in children],
        tool_invocations=[ToolInvocationOut.model_validate(t) for t in tools],
        artifacts=[ArtifactOut.model_validate(a) for a in artifacts],
        skills=execution.skills,
        granted_permissions=execution.granted_permissions,
    )


@router.get("/{execution_id}/events", response_model=list[EventOut])
async def list_events(
    request: Request,
    session: Session,
    execution_id: uuid.UUID,
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
) -> list[EventOut]:
    """The timeline of the execution tree (the execution, its sub-agents, and theirs)."""
    execution, _ = await owned(request, session, Execution, execution_id, READ)
    rows = await session.execute(
        select(ExecutionEvent)
        .where(
            ExecutionEvent.root_execution_id == execution.root_execution_id,
            ExecutionEvent.id > after,
        )
        .order_by(ExecutionEvent.id)
        .limit(limit)
    )
    return [EventOut.model_validate(e) for e in rows.scalars()]


@router.get("/{execution_id}/stream", response_class=StreamingResponse)
async def stream_events(
    request: Request,
    session: Session,
    execution_id: uuid.UUID,
    after: int = Query(default=0, ge=0),
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Server-Sent Events: `id` is the event ID, so clients resume with `Last-Event-ID` or `?after=`."""
    execution, _ = await owned(request, session, Execution, execution_id, READ)
    root_id = execution.root_execution_id
    cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else after
    sessions = get_state(request).rt.sessions

    async def events() -> AsyncIterator[str]:
        nonlocal cursor
        idle = 0.0
        while True:
            if await request.is_disconnected():
                return
            async with sessions() as s:
                rows = list(
                    (
                        await s.execute(
                            select(ExecutionEvent)
                            .where(
                                ExecutionEvent.root_execution_id == root_id,
                                ExecutionEvent.id > cursor,
                            )
                            .order_by(ExecutionEvent.id)
                            .limit(200)
                        )
                    ).scalars()
                )
                root = await s.get(Execution, root_id)
            for event in rows:
                cursor = event.id
                payload = {
                    "execution_id": str(event.execution_id),
                    "created_at": event.created_at.isoformat(),
                    **event.payload,
                }
                yield f"id: {event.id}\nevent: {event.type}\ndata: {json.dumps(payload, default=str)}\n\n"
            if rows:
                idle = 0.0
                continue
            if (
                root is None
                or (lifecycle.is_terminal(root.status) and root.status != "FAILED")
                or root.status == "PAUSED"
            ):
                yield f"event: end\ndata: {json.dumps({'status': root.status if root else None})}\n\n"
                return
            if root.status == "FAILED":
                yield f"event: end\ndata: {json.dumps({'status': 'FAILED'})}\n\n"
                return
            idle += _POLL_SECONDS
            if idle >= _KEEPALIVE_SECONDS:
                idle = 0.0
                yield ": keep-alive\n\n"
            await asyncio.sleep(_POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


Command = Literal["cancel", "pause", "resume", "retry"]


@router.post("/{execution_id}/{command}", response_model=ExecutionSummary)
async def control(
    request: Request, session: Session, execution_id: uuid.UUID, command: Command
) -> ExecutionSummary:
    execution, auth = await owned(request, session, Execution, execution_id, EXECUTE)
    if execution.depth != 0:
        raise ProblemError(
            409, "not_a_root_execution", "Control the top-level execution; sub-agents follow it."
        )
    if command == "cancel":
        if lifecycle.is_terminal(execution.status):
            raise ProblemError(
                409, "invalid_transition", f"The execution is already {execution.status}."
            )
        await cancel(session, execution)
    elif command == "pause":
        if execution.status not in {"QUEUED", "RUNNING", "WAITING_FOR_TOOL", "RETRYING"}:
            raise ProblemError(
                409,
                "invalid_transition",
                f"An execution in state {execution.status} cannot be paused.",
            )
        execution.pause_requested_at = func.now()
    else:
        expected = "PAUSED" if command == "resume" else "FAILED"
        if execution.status != expected:
            raise ProblemError(
                409, "invalid_transition", f"Only {expected} executions can be {command}d."
            )
        await requeue(
            get_state(request).rt,
            session,
            execution,
            auth,
            extract_credential(request),
            extend_seconds=300,
        )
    audit(
        session,
        auth=auth,
        action=f"execution.{command}_requested",
        organization_id=execution.organization_id,
        workspace_id=execution.workspace_id,
        resource_type="agent_execution",
        resource_id=execution.id,
    )
    await session.commit()
    if command in {"resume", "retry"}:
        await _enqueue(request, execution.id)
    await session.refresh(execution)
    return await summary(session, execution)
