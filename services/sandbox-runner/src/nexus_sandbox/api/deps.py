"""Shared FastAPI dependencies: state, sessions, authorization, tenant-checked lookups."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_sandbox.models import OutboxEvent, Sandbox
from nexus_sandbox.runtime import Runtime
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import not_found, permission_denied
from nexus_service.outbox import enqueue_audit_event

READ = "repository:read"
EXECUTE = "sandbox:execute"


def get_runtime(request: Request) -> Runtime:
    rt: Runtime = request.app.state.sandbox
    return rt


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with get_runtime(request).sessions() as session:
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
    rt = get_runtime(request)
    auth = await rt.authorizer.authorize(
        extract_credential(request), organization_id=organization_id, workspace_id=workspace_id
    )
    request.state.auth = auth
    if auth.workspace_id != workspace_id or (
        organization_id is not None and auth.organization_id != organization_id
    ):
        raise not_found()
    if not auth.has(permission):
        if auth.organization_id is not None:
            async with rt.sessions() as session, session.begin():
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


async def owned_sandbox(
    request: Request, session: AsyncSession, sandbox_id: uuid.UUID, permission: str
) -> tuple[Sandbox, AuthContext]:
    """The sandbox, after checking the caller's permission in the sandbox's own workspace (404 otherwise)."""
    sandbox = await session.get(Sandbox, sandbox_id)
    if sandbox is None:
        raise not_found()
    auth = await authorize(
        request,
        permission,
        workspace_id=sandbox.workspace_id,
        organization_id=sandbox.organization_id,
    )
    return sandbox, auth
