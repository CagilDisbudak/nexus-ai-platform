"""Executions: submit, inspect, stream the timeline (SSE), cancel, pause, resume, retry."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import BigInteger, Text, cast, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents import lifecycle
from nexus_agents.api.deps import EXECUTE, READ, audit, authorize, get_session, get_state, owned
from nexus_agents.clients import UpstreamError
from nexus_agents.executions import cancel, pending_approvals, requeue, submit
from nexus_agents.models import (
    Agent,
    AgentVersion,
    Artifact,
    Execution,
    ExecutionEvent,
    OutboxEvent,
    ToolInvocation,
)
from nexus_agents.schemas import (
    ArtifactOut,
    EventOut,
    ExecutionCreate,
    ExecutionDetail,
    ExecutionPage,
    ExecutionReport,
    ExecutionSummary,
    ReportAgent,
    ReportApproval,
    ToolCallStats,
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
    if agent is None or version is None:  # foreign keys
        raise RuntimeError("Execution references a missing agent or version.")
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
        context=execution.context or {},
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
    if body.context.repository_id is not None:
        try:
            await get_state(request).rt.code.repository(
                extract_credential(request), body.context.repository_id
            )
        except UpstreamError as exc:
            if exc.status in {401, 403, 404}:
                raise ProblemError(
                    400,
                    "unknown_repository",
                    "The repository does not exist in this workspace or cannot be read.",
                ) from exc
            raise ProblemError(
                503, "knowledge_engine_unavailable", "The repository cannot be checked right now."
            ) from exc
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
        context=body.context.model_dump(mode="json", exclude_none=True),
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


def _duration(execution: Execution) -> float | None:
    if execution.started_at is None:
        return None
    end = execution.completed_at or datetime.now(UTC)
    return round((end - execution.started_at).total_seconds(), 3)


@router.get("/{execution_id}/report", response_model=ExecutionReport)
async def execution_report(
    request: Request, session: Session, execution_id: uuid.UUID
) -> ExecutionReport:
    """Duration, model calls, tokens, cost, tool calls, approvals, test and scan results, pull requests, artifacts,
    and audit actions of the execution tree (DEMO-001 report). Computed from records, not written by a model."""
    execution, _ = await owned(request, session, Execution, execution_id, READ)
    root = await session.get(Execution, execution.root_execution_id)
    if root is None:
        raise ProblemError(404, "not_found", "Not found.")
    tree = list(
        (
            await session.execute(
                select(Execution)
                .where(Execution.root_execution_id == root.id)
                .order_by(Execution.depth, Execution.created_at)
            )
        ).scalars()
    )
    ids = [e.id for e in tree]
    agents = {
        a.id: a.key
        for a in (
            await session.execute(select(Agent).where(Agent.id.in_({e.agent_id for e in tree})))
        ).scalars()
    }
    invocations = list(
        (
            await session.execute(
                select(ToolInvocation)
                .where(ToolInvocation.execution_id.in_(ids))
                .order_by(ToolInvocation.started_at)
            )
        ).scalars()
    )
    stats: dict[str, dict[str, int]] = {}
    latest: dict[str, dict[str, Any]] = {}
    pulls: list[dict[str, Any]] = []
    approvals: list[ReportApproval] = []
    for call in invocations:
        entry = stats.setdefault(
            call.tool, {"total": 0, "completed": 0, "failed": 0, "denied": 0, "waiting": 0}
        )
        entry["total"] += 1
        key = "waiting" if call.status == "waiting_approval" else call.status
        if key in entry:
            entry[key] += 1
        if call.approval_id is not None:
            approvals.append(
                ReportApproval(approval_id=call.approval_id, tool=call.tool, status=call.status)
            )
        if call.status == "completed" and call.result:
            latest[call.tool] = call.result
            if call.tool.endswith("create_pull_request"):
                pull = (call.result.get("structured") or {}).get("pull_request")
                if pull:
                    pulls.append(pull)
    model_calls = (
        await session.execute(
            select(func.count())
            .select_from(ExecutionEvent)
            .where(
                ExecutionEvent.root_execution_id == root.id, ExecutionEvent.type == "model_response"
            )
        )
    ).scalar_one()
    tree_ids = {str(i) for i in ids}
    actions: dict[str, int] = {}
    payloads: list[dict[str, Any]] = list(
        (
            await session.execute(
                select(OutboxEvent.payload).where(
                    OutboxEvent.payload["resource_id"].astext.in_(tree_ids)
                )
            )
        ).scalars()
    )
    for payload in payloads:
        actions[payload["action"]] = actions.get(payload["action"], 0) + 1
    artifacts = list(
        (
            await session.execute(
                select(Artifact).where(Artifact.execution_id.in_(ids)).order_by(Artifact.created_at)
            )
        ).scalars()
    )
    return ExecutionReport(
        execution=await summary(session, root),
        duration_seconds=_duration(root),
        model_calls=model_calls,
        tokens_used=root.tokens_used,
        cost_usd=root.cost_usd,
        agents=[
            ReportAgent(
                execution_id=e.id,
                agent_key=agents.get(e.agent_id, ""),
                depth=e.depth,
                status=e.status,
                iterations=e.iterations,
                tokens_used=e.tokens_used,
                cost_usd=e.cost_usd,
                duration_seconds=_duration(e),
            )
            for e in tree
        ],
        tool_calls=[
            ToolCallStats(
                tool=tool,
                total=v["total"],
                completed=v["completed"],
                failed=v["failed"],
                denied=v["denied"],
                waiting_approval=v["waiting"],
            )
            for tool, v in sorted(stats.items())
        ],
        approvals=approvals,
        tests=(latest.get("sandbox_run_tests") or {}).get("results"),
        security=(latest.get("sandbox_security_scan") or {}).get("results"),
        diff_stat=(latest.get("sandbox_diff") or {}).get("stat"),
        pull_requests=pulls,
        artifacts=[ArtifactOut.model_validate(a) for a in artifacts],
        audit_actions=dict(sorted(actions.items())),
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


_CURSOR = re.compile(r"^(\d{1,20})-(\d{1,20})$")
Cursor = tuple[int, int]


def parse_cursor(value: str | None) -> Cursor:
    """SSE event IDs are opaque `<transaction>-<event>` cursors; anything else starts from the beginning."""
    match = _CURSOR.match(value or "")
    return (int(match[1]), int(match[2])) if match else (0, 0)


def format_cursor(event: ExecutionEvent) -> str:
    return f"{event.tx_id}-{event.id}"


async def committed_events(
    session: AsyncSession, root_id: uuid.UUID, cursor: Cursor, *, settled_only: bool = True
) -> list[ExecutionEvent]:
    """Events after `cursor` in an order that never skips an event committed late.

    Parallel sub-agents insert events in concurrent transactions, which commit in a different order than they
    draw IDs, so "ID greater than the last one sent" would lose events. Instead only transactions older than
    every transaction still in progress (`pg_snapshot_xmin`) are read, ordered by `(tx_id, id)`: an event that
    becomes visible later belongs to a newer transaction and therefore sorts after the cursor.
    `settled_only=False` drains whatever is visible (used once the execution tree is finished).
    """
    query = select(ExecutionEvent).where(
        ExecutionEvent.root_execution_id == root_id,
        tuple_(ExecutionEvent.tx_id, ExecutionEvent.id)
        > tuple_(literal(cursor[0]), literal(cursor[1])),
    )
    if settled_only:
        horizon = cast(cast(func.pg_snapshot_xmin(func.pg_current_snapshot()), Text), BigInteger)
        query = query.where(ExecutionEvent.tx_id < horizon)
    rows = await session.execute(query.order_by(ExecutionEvent.tx_id, ExecutionEvent.id).limit(200))
    return list(rows.scalars())


def _finished(root: Execution | None) -> bool:
    return root is None or lifecycle.is_terminal(root.status) or root.status == "PAUSED"


@router.get(
    "/{execution_id}/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "`text/event-stream` of timeline events (`id`, `event`, `data` as JSON), keep-alive "
            "comments, and a final `end` event with the tree's status.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def stream_events(
    request: Request,
    session: Session,
    execution_id: uuid.UUID,
    after: Annotated[
        str | None, Query(max_length=48, description="An SSE event ID to resume after.")
    ] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Server-Sent Events for the execution tree. Event IDs are opaque cursors: resume with `Last-Event-ID`
    (or `?after=`). The stream ends with an `end` event when the tree is finished or paused."""
    execution, _ = await owned(request, session, Execution, execution_id, READ)
    root_id = execution.root_execution_id
    cursor = parse_cursor(last_event_id or after)
    sessions = get_state(request).rt.sessions

    async def events() -> AsyncIterator[str]:
        nonlocal cursor
        idle = 0.0
        while True:
            if await request.is_disconnected():
                return
            async with sessions() as s:
                # Read the status first: once it is final, every event written before it is visible.
                root = await s.get(Execution, root_id)
                finished = _finished(root)
                rows = await committed_events(s, root_id, cursor, settled_only=not finished)
            for event in rows:
                cursor = (event.tx_id, event.id)
                payload = {
                    "execution_id": str(event.execution_id),
                    "created_at": event.created_at.isoformat(),
                    **event.payload,
                }
                yield (
                    f"id: {format_cursor(event)}\nevent: {event.type}\n"
                    f"data: {json.dumps(payload, default=str)}\n\n"
                )
            if rows:
                idle = 0.0
                continue
            if finished:
                status = root.status if root else None
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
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
        to_cancel = await pending_approvals(session, execution.root_execution_id)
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
    if command == "cancel":
        # Best effort: pending approvals of a cancelled execution are withdrawn from the approval center.
        for approval_id in to_cancel:
            with contextlib.suppress(UpstreamError):
                await get_state(request).rt.control_plane.cancel_approval(
                    approval_id, "The execution was cancelled."
                )
    if command in {"resume", "retry"}:
        await _enqueue(request, execution.id)
    await session.refresh(execution)
    return await summary(session, execution)
