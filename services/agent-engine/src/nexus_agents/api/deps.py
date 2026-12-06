"""Shared FastAPI dependencies: state, sessions, authorization, tenant-checked lookups."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents.models import OutboxEvent
from nexus_agents.state import AgentsState
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import not_found, permission_denied
from nexus_service.outbox import enqueue_audit_event

READ = "agent:read"
CONFIGURE = "agent:configure"
EXECUTE = "agent:execute"
MEMORY_READ = "memory:read"
MEMORY_MANAGE = "memory:manage"


def get_state(request: Request) -> AgentsState:
    state: AgentsState = request.app.state.agents
    return state


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with get_state(request).rt.sessions() as session:
        yield session


def audit(session: AsyncSession, *, auth: AuthContext, **fields: Any) -> None:
    enqueue_audit_event(session, OutboxEvent, auth=auth, **fields)


async def authorize(
    request: Request,
    permission: str,
    *,
    workspace_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
) -> AuthContext:
    state = get_state(request)
    auth = await state.rt.authorizer.authorize(
        extract_credential(request), organization_id=organization_id, workspace_id=workspace_id
    )
    if auth.workspace_id != workspace_id or (
        organization_id is not None and auth.organization_id != organization_id
    ):
        raise not_found()
    if not auth.has(permission):
        if auth.organization_id is not None:
            async with state.rt.sessions() as session, session.begin():
                audit(
                    session,
                    auth=auth,
                    action="authorization.denied",
                    organization_id=auth.organization_id,
                    workspace_id=auth.workspace_id,
                    outcome="denied",
                    metadata={
                        "permission": permission,
                        "method": request.method,
                        "path": request.url.path,
                    },
                )
        raise permission_denied(permission)
    return auth


async def owned(
    request: Request,
    session: AsyncSession,
    model: type[Any],
    item_id: uuid.UUID,
    permission: str,
) -> tuple[Any, AuthContext]:
    row = await session.get(model, item_id)
    if row is None or getattr(row, "archived_at", None) is not None:
        raise not_found()
    auth = await authorize(
        request, permission, workspace_id=row.workspace_id, organization_id=row.organization_id
    )
    return row, auth
