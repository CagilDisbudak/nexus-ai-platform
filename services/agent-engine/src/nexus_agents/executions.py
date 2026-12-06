"""Execution commands: submit (idempotent), delegate to sub-agents, cancel, pause, resume, retry (ADR-0022/23).

Submission exchanges the caller's credential for a delegation token scoped to what the agent tree can use
and the caller holds, stores it encrypted, and queues the execution. `Idempotency-Key` makes submission
safe to repeat: the same key and payload return the original execution; a different payload returns 409
(DIST-001, API-005).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents import lifecycle
from nexus_agents.models import (
    Agent,
    AgentVersion,
    Execution,
    IdempotencyRecord,
    OutboxEvent,
    SkillVersion,
    ToolInvocation,
)
from nexus_agents.runtime import Runtime, emit, lock, transition
from nexus_agents.tool_catalog import MCP_PERMISSIONS, required_permissions
from nexus_common.ids import uuid7
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError, not_found
from nexus_service.outbox import enqueue_audit_event

_DELEGATION_MARGIN_SECONDS = 300


def principal_key(auth: AuthContext) -> str:
    return f"api_key:{auth.api_key_id}" if auth.api_key_id else f"user:{auth.user_id}"


def fingerprint(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


async def resolve_agent(
    session: AsyncSession,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    key: str,
    version: int | None = None,
) -> tuple[Agent, AgentVersion]:
    agent = (
        await session.execute(
            select(Agent).where(
                Agent.organization_id == organization_id,
                Agent.workspace_id == workspace_id,
                Agent.key == key,
                Agent.archived_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if agent is None:
        raise not_found(f"Agent {key!r} not found in this workspace.")
    if version is None:
        if agent.current_version_id is None:
            raise ProblemError(409, "agent_has_no_version", f"Agent {key!r} has no version yet.")
        agent_version = await session.get(AgentVersion, agent.current_version_id)
    else:
        agent_version = (
            await session.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == agent.id, AgentVersion.version == version
                )
            )
        ).scalar_one_or_none()
    if agent_version is None:
        raise not_found(f"Version {version} of agent {key!r} not found.")
    return agent, agent_version


async def tree_permissions(
    session: AsyncSession,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    config: dict[str, Any],
    depth: int,
    max_depth: int,
) -> frozenset[str]:
    """Permissions the agent and every sub-agent it may delegate to could need."""
    needed = set(required_permissions(config.get("tools", []), config.get("mcp_tools", [])))
    if depth < max_depth:
        for key in config.get("sub_agents", []):
            try:
                _, child_version = await resolve_agent(session, organization_id, workspace_id, key)
            except ProblemError:
                continue
            needed |= await tree_permissions(
                session, organization_id, workspace_id, child_version.config, depth + 1, max_depth
            )
    return frozenset(needed)


async def skill_snapshot(session: AsyncSession, version: AgentVersion) -> list[dict[str, Any]]:
    ids = [uuid.UUID(str(skill_id)) for skill_id in version.config.get("skills", [])]
    if not ids:
        return []
    rows = await session.execute(
        select(SkillVersion).where(
            SkillVersion.id.in_(ids), SkillVersion.workspace_id == version.workspace_id
        )
    )
    return [
        {
            "id": str(s.id),
            "name": s.metadata_.get("name"),
            "version": s.version,
            "allowed_tools": s.allowed_tools,
            "content_hash": s.content_hash,
        }
        for s in rows.scalars()
    ]


async def submit(
    rt: Runtime,
    session: AsyncSession,
    auth: AuthContext,
    credential: str,
    *,
    agent_key: str,
    task: str,
    version_number: int | None,
    idempotency_key: str | None,
    body: dict[str, Any],
    context: dict[str, Any] | None = None,
) -> tuple[Execution, bool]:
    """Create and queue an execution; returns `(execution, created)`."""
    organization_id, workspace_id, _ = auth.workspace_scope()
    principal = principal_key(auth)
    digest = fingerprint(body)
    if idempotency_key is not None:
        record = (
            await session.execute(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.organization_id == organization_id,
                    IdempotencyRecord.principal == principal,
                    IdempotencyRecord.key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if record is not None:
            if record.fingerprint != digest:
                raise ProblemError(
                    409,
                    "idempotency_conflict",
                    "This Idempotency-Key was already used with a different request.",
                )
            existing = await session.get(Execution, record.execution_id)
            if existing is None:  # cascade keeps them together
                raise RuntimeError("The idempotency record points to a missing execution.")
            return existing, False

    agent, version = await resolve_agent(
        session, organization_id, workspace_id, agent_key, version_number
    )
    needed = await tree_permissions(
        session, organization_id, workspace_id, version.config, 0, rt.settings.max_delegation_depth
    )
    if "model:invoke" not in auth.permissions:
        raise ProblemError(
            403, "permission_denied", "Running an agent requires the model:invoke permission."
        )
    scopes = sorted(needed & auth.permissions)
    timeout = min(int(version.config.get("timeout_seconds", 300)), rt.settings.max_timeout_seconds)
    execution_id = uuid7()
    delegation = await rt.control_plane.delegate(
        credential,
        workspace_id=workspace_id,
        scopes=scopes,
        ttl_seconds=delegation_ttl(rt, timeout, bool(needed & MCP_PERMISSIONS)),
        reference=str(execution_id),
    )
    now = datetime.now(UTC)
    execution = Execution(
        id=execution_id,
        organization_id=organization_id,
        workspace_id=workspace_id,
        agent_id=agent.id,
        agent_version_id=version.id,
        root_execution_id=execution_id,
        depth=0,
        status="CREATED",
        task=task,
        deadline_at=now + timedelta(seconds=timeout),
        token_budget=version.config.get("token_budget"),
        cost_budget_usd=version.config.get("cost_budget_usd"),
        requested_by=auth.user_id,
        api_key_id=auth.api_key_id,
        delegation_ciphertext=rt.box.encrypt(delegation.token, execution_id=execution_id),
        delegation_expires_at=delegation.expires_at,
        granted_permissions=delegation.scopes,
        skills=await skill_snapshot(session, version),
        context=context or {},
    )
    session.add(execution)
    await session.flush()
    emit(
        session,
        execution,
        "created",
        {"agent": agent.key, "version": version.version, "task": task[:2000]},
    )
    missing = sorted(needed - set(scopes))
    if missing:
        emit(
            session,
            execution,
            "warning",
            {
                "message": f"Tools needing {', '.join(missing)} will be refused: the requester lacks them."
            },
        )
    await transition(session, execution, "QUEUED")
    if idempotency_key is not None:
        session.add(
            IdempotencyRecord(
                organization_id=organization_id,
                principal=principal,
                key=idempotency_key,
                fingerprint=digest,
                execution_id=execution_id,
            )
        )
    enqueue_audit_event(
        session,
        OutboxEvent,
        auth=auth,
        action="execution.submitted",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="agent_execution",
        resource_id=execution_id,
        metadata={
            "agent": agent.key,
            "version": version.version,
            "scopes": scopes,
            "delegation_id": delegation.delegation_id,
        },
    )
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent request with the same key won the race; return its execution.
        await session.rollback()
        if idempotency_key is None:
            raise
        return await submit(
            rt, session, auth, credential, agent_key=agent_key, task=task, version_number=version_number,
            idempotency_key=idempotency_key, body=body,
        )  # fmt: skip
    return execution, True


async def create_child(
    rt: Runtime, parent: Execution, child_id: uuid.UUID, agent_key: str, task: str, token: str
) -> None:
    """Create the sub-execution for a delegation (idempotent: the ID derives from the tool invocation)."""
    async with rt.sessions() as session, session.begin():
        if await session.get(Execution, child_id) is not None:
            return
        if parent.depth + 1 > rt.settings.max_delegation_depth:
            raise ProblemError(409, "delegation_depth_exceeded", "Delegations may not nest deeper.")
        _, version = await resolve_agent(
            session, parent.organization_id, parent.workspace_id, agent_key
        )
        timeout = min(
            int(version.config.get("timeout_seconds", 300)), rt.settings.max_timeout_seconds
        )
        deadline = min(parent.deadline_at, datetime.now(UTC) + timedelta(seconds=timeout))
        await session.execute(
            insert(Execution)
            .values(
                id=child_id,
                organization_id=parent.organization_id,
                workspace_id=parent.workspace_id,
                agent_id=version.agent_id,
                agent_version_id=version.id,
                parent_execution_id=parent.id,
                root_execution_id=parent.root_execution_id,
                depth=parent.depth + 1,
                status="QUEUED",
                task=task,
                deadline_at=deadline,
                requested_by=parent.requested_by,
                api_key_id=parent.api_key_id,
                delegation_ciphertext=rt.box.encrypt(token, execution_id=child_id),
                delegation_expires_at=parent.delegation_expires_at,
                granted_permissions=parent.granted_permissions,
                skills=await skill_snapshot(session, version),
                context=dict(parent.context or {}),
            )
            .on_conflict_do_nothing()
        )
        child = await session.get(Execution, child_id)
        if child is None:  # just inserted
            raise RuntimeError("The child execution is missing after it was created.")
        emit(
            session,
            child,
            "created",
            {
                "agent": agent_key,
                "version": version.version,
                "task": task[:2000],
                "parent": str(parent.id),
            },
        )
        emit(
            session,
            parent,
            "delegated",
            {"child": str(child_id), "agent": agent_key, "task": task[:500]},
        )


async def cancel(session: AsyncSession, root: Execution) -> None:
    """Request cancellation of the whole tree; executions that are not running stop immediately."""
    now = datetime.now(UTC)
    await session.execute(
        update(Execution)
        .where(Execution.root_execution_id == root.root_execution_id)
        .values(cancel_requested_at=now)
    )
    rows = await session.execute(
        select(Execution)
        .where(Execution.root_execution_id == root.root_execution_id)
        .with_for_update()
    )
    for execution in rows.scalars():
        if execution.status in {"CREATED", "QUEUED", "PAUSED", "WAITING_FOR_APPROVAL"}:
            await transition(
                session,
                execution,
                "CANCELLED",
                code="cancelled",
                message="The execution was cancelled.",
            )


def delegation_ttl(rt: Runtime, timeout_seconds: int, mcp_tools: bool) -> int:
    """Long enough for the run (plus an approval wait when MCP tools may need one), within the cap."""
    wanted = timeout_seconds + _DELEGATION_MARGIN_SECONDS
    if mcp_tools:
        wanted += rt.settings.approval_wait_seconds
    return min(wanted, rt.settings.delegation_max_ttl_seconds)


async def pending_approvals(session: AsyncSession, root_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.execute(
        select(ToolInvocation.approval_id)
        .join(Execution, Execution.id == ToolInvocation.execution_id)
        .where(
            Execution.root_execution_id == root_id,
            ToolInvocation.status == "waiting_approval",
            ToolInvocation.approval_id.is_not(None),
        )
    )
    return [approval_id for approval_id in rows.scalars() if approval_id is not None]


async def refresh_delegation(rt: Runtime, execution: Execution, credential: str) -> None:
    timeout = max(60, int((execution.deadline_at - datetime.now(UTC)).total_seconds()))
    delegation = await rt.control_plane.delegate(
        credential,
        workspace_id=execution.workspace_id,
        scopes=list(execution.granted_permissions),
        ttl_seconds=delegation_ttl(
            rt, timeout, bool(set(execution.granted_permissions) & MCP_PERMISSIONS)
        ),
        reference=str(execution.id),
    )
    execution.delegation_ciphertext = rt.box.encrypt(delegation.token, execution_id=execution.id)
    execution.delegation_expires_at = delegation.expires_at


async def requeue(
    rt: Runtime,
    session: AsyncSession,
    execution: Execution,
    auth: AuthContext,
    credential: str,
    *,
    extend_seconds: int,
) -> None:
    """Resume a paused execution or retry a failed one from its last checkpoint (same requester only)."""
    if auth.user_id != execution.requested_by:
        raise ProblemError(
            403,
            "permission_denied",
            "Only the person who started an execution can resume or retry it.",
        )
    locked = await lock(session, execution.id)
    if locked.status not in {"PAUSED", "FAILED"}:
        raise ProblemError(
            409, "invalid_transition", f"An execution in state {locked.status} cannot be resumed."
        )
    now = datetime.now(UTC)
    if locked.deadline_at <= now:
        locked.deadline_at = now + timedelta(seconds=extend_seconds)
    await refresh_delegation(rt, locked, credential)
    locked.pause_requested_at = None
    locked.error_code = None
    locked.error_message = None
    lifecycle.check(locked.status, "QUEUED")
    await transition(session, locked, "QUEUED")
