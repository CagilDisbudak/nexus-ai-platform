"""Shared runtime for executions: dependencies, timeline events, locked state transitions, and controls."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_agents import lifecycle
from nexus_agents.clients import (
    CodeClient,
    ControlPlaneClient,
    GatewayClient,
    HubClient,
    KnowledgeClient,
    SandboxClient,
)
from nexus_agents.config import Settings
from nexus_agents.models import Execution, ExecutionEvent, OutboxEvent
from nexus_agents.secrets_box import SecretBox
from nexus_service.authz import ControlPlaneAuthorizer
from nexus_service.outbox import enqueue_audit_event, system_actor

ENGINE_ACTOR = system_actor("agent-engine")


@dataclass
class Runtime:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    control_plane: ControlPlaneClient
    authorizer: ControlPlaneAuthorizer
    gateway: GatewayClient
    knowledge: KnowledgeClient
    hub: HubClient
    code: CodeClient
    sandboxes: SandboxClient
    box: SecretBox
    checkpointer: Any = None  # AsyncPostgresSaver; only workers need it


class ExecutionStop(Exception):  # noqa: N818 - control flow, not an error condition
    """Ends a run: `status` is the next lifecycle state, `code` and `message` describe why."""

    def __init__(self, status: str, code: str | None = None, message: str | None = None) -> None:
        super().__init__(message or status)
        self.status = status
        self.code = code
        self.message = message


def emit(session: AsyncSession, execution: Execution, type_: str, payload: dict[str, Any]) -> None:
    session.add(
        ExecutionEvent(
            organization_id=execution.organization_id,
            workspace_id=execution.workspace_id,
            root_execution_id=execution.root_execution_id,
            execution_id=execution.id,
            type=type_,
            payload=payload,
        )
    )


async def record(rt: Runtime, execution_id: uuid.UUID, type_: str, payload: dict[str, Any]) -> None:
    async with rt.sessions() as session, session.begin():
        execution = await session.get(Execution, execution_id)
        if execution is not None:
            emit(session, execution, type_, payload)


async def transition(
    session: AsyncSession,
    execution: Execution,
    target: str,
    *,
    code: str | None = None,
    message: str | None = None,
) -> None:
    """Apply a validated transition to a row the caller has locked, with a timeline event."""
    lifecycle.check(execution.status, target)
    previous = execution.status
    execution.status = target
    now = datetime.now(UTC)
    if target == "RUNNING" and execution.started_at is None:
        execution.started_at = now
    if target in {"RUNNING", "RETRYING", "WAITING_FOR_TOOL"}:
        execution.heartbeat_at = now
    if lifecycle.is_terminal(target):
        execution.completed_at = now
    if code is not None:
        execution.error_code = code
        execution.error_message = (message or "")[:1000]
    elif target in {"QUEUED", "RUNNING"}:
        # Running again: a previous pause or failure reason no longer describes the execution (the timeline keeps it).
        execution.error_code = None
        execution.error_message = None
    payload: dict[str, Any] = {"from": previous, "to": target}
    if code:
        payload.update(code=code, message=message)
    emit(session, execution, "status", payload)
    if lifecycle.is_terminal(target):
        enqueue_audit_event(
            session,
            OutboxEvent,
            actor=ENGINE_ACTOR,
            action=f"execution.{target.lower()}",
            outcome="success" if target == "COMPLETED" else "failure",
            organization_id=execution.organization_id,
            workspace_id=execution.workspace_id,
            resource_type="agent_execution",
            resource_id=execution.id,
            metadata={
                "requested_by": str(execution.requested_by),
                "agent_id": str(execution.agent_id),
                "error_code": code,
                "iterations": execution.iterations,
                "tokens": execution.tokens_used,
            },
        )


async def lock(session: AsyncSession, execution_id: uuid.UUID) -> Execution:
    row: Execution = (
        await session.execute(
            select(Execution).where(Execution.id == execution_id).with_for_update()
        )
    ).scalar_one()
    return row


async def move(
    rt: Runtime,
    execution_id: uuid.UUID,
    target: str,
    *,
    code: str | None = None,
    message: str | None = None,
) -> None:
    async with rt.sessions() as session, session.begin():
        execution = await lock(session, execution_id)
        if execution.status != target:
            await transition(session, execution, target, code=code, message=message)


async def heartbeat(rt: Runtime, execution_id: uuid.UUID) -> None:
    async with rt.sessions() as session, session.begin():
        await session.execute(
            update(Execution)
            .where(Execution.id == execution_id)
            .values(heartbeat_at=datetime.now(UTC))
        )


async def check_controls(rt: Runtime, execution_id: uuid.UUID) -> Execution:
    """Stop the run for cancellation, pause, deadline, or exhausted budgets (AGT-004)."""
    async with rt.sessions() as session, session.begin():
        execution = await session.get(Execution, execution_id)
        if execution is None:  # the row exists while its run is active
            raise RuntimeError("The execution row disappeared while it was running.")
        execution.heartbeat_at = datetime.now(UTC)
        root = (
            execution
            if execution.root_execution_id == execution.id
            else await session.get(Execution, execution.root_execution_id)
        )
    if execution.cancel_requested_at is not None or (
        root is not None and root.cancel_requested_at is not None
    ):
        raise ExecutionStop("CANCELLED", "cancelled", "The execution was cancelled.")
    if datetime.now(UTC) >= execution.deadline_at:
        raise ExecutionStop(
            "TIMED_OUT", "deadline_exceeded", "The execution exceeded its time limit."
        )
    if execution.pause_requested_at is not None and execution.depth == 0:
        raise ExecutionStop("PAUSED")
    if root is not None:
        if root.token_budget is not None and root.tokens_used >= root.token_budget:
            raise ExecutionStop(
                "FAILED",
                "budget_exceeded",
                f"The token budget of {root.token_budget} tokens is spent.",
            )
        if root.cost_budget_usd is not None and root.cost_usd >= root.cost_budget_usd:
            raise ExecutionStop(
                "FAILED",
                "budget_exceeded",
                f"The cost budget of {root.cost_budget_usd} USD is spent.",
            )
    return execution


async def add_usage(rt: Runtime, execution: Execution, tokens: int, cost: Decimal) -> None:
    """Count usage on the execution and on its root, where the tree's budgets are enforced."""
    async with rt.sessions() as session, session.begin():
        ids = {execution.id, execution.root_execution_id}
        await session.execute(
            update(Execution)
            .where(Execution.id.in_(ids))
            .values(tokens_used=Execution.tokens_used + tokens, cost_usd=Execution.cost_usd + cost)
        )
