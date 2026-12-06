"""Shared FastAPI dependencies: gateway state, database sessions, and permission checks."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_gateway.audit import enqueue_audit_event
from nexus_gateway.errors import ProblemError, permission_denied
from nexus_gateway.security.authz import AuthContext, extract_credential
from nexus_gateway.service import GatewayState


def get_state(request: Request) -> GatewayState:
    state: GatewayState = request.app.state.gateway
    return state


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with get_state(request).sessions() as session:
        yield session


async def _deny(
    state: GatewayState, auth: AuthContext, permission: str, request: Request
) -> ProblemError:
    if auth.organization_id is not None:
        async with state.sessions() as session, session.begin():
            enqueue_audit_event(
                session,
                action="authorization.denied",
                auth=auth,
                organization_id=auth.organization_id,
                workspace_id=auth.workspace_id,
                outcome="denied",
                metadata={
                    "permission": permission,
                    "method": request.method,
                    "path": request.url.path,
                },
            )
    return permission_denied(permission)


async def authorize(
    request: Request,
    permission: str,
    *,
    organization_id: uuid.UUID | None = None,
    workspace_id: uuid.UUID | None = None,
) -> AuthContext:
    state = get_state(request)
    auth = await state.authorizer.authorize(
        extract_credential(request), organization_id=organization_id, workspace_id=workspace_id
    )
    if not auth.has(permission):
        raise await _deny(state, auth, permission, request)
    return auth


def require_org(permission: str) -> Callable[[Request, uuid.UUID], Awaitable[AuthContext]]:
    async def dependency(request: Request, organization_id: uuid.UUID) -> AuthContext:
        return await authorize(request, permission, organization_id=organization_id)

    return dependency
