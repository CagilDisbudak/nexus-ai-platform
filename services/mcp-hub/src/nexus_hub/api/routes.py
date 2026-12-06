"""MCP hub HTTP API: servers, tools and their policies, the agent catalog, tool calls, and invocation records."""

from __future__ import annotations

import contextlib
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_hub import services
from nexus_hub.api.deps import MANAGE, READ, authorize, get_runtime, get_session, owned
from nexus_hub.models import McpServer, McpTool, ToolInvocation
from nexus_hub.policy import needs_approval, permission_for
from nexus_hub.schemas import (
    CatalogTool,
    InvocationOut,
    InvocationPage,
    InvokeRequest,
    InvokeResult,
    ServerCreate,
    ServerOut,
    ServerUpdate,
    StdioServerOut,
    ToolCounts,
    ToolOut,
    ToolUpdate,
)
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import ProblemError, not_found

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])
Session = Annotated[AsyncSession, Depends(get_session)]


async def _server_out(session: AsyncSession, server: McpServer) -> ServerOut:
    counts = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(McpTool.enabled),
                func.count().filter(McpTool.review_state != "reviewed", McpTool.missing.is_(False)),
            ).where(McpTool.server_id == server.id)
        )
    ).one()
    return ServerOut(
        id=server.id,
        organization_id=server.organization_id,
        workspace_id=server.workspace_id,
        key=server.key,
        name=server.name,
        description=server.description,
        transport=server.transport,
        url=server.url,
        stdio_server=server.stdio_server,
        has_credential=server.credential_ciphertext is not None,
        credential_header=server.credential_header,
        credential_hint=server.credential_hint,
        timeout_seconds=server.timeout_seconds,
        enabled=server.enabled,
        status=server.status,
        last_error=server.last_error,
        last_checked_at=server.last_checked_at,
        discovered_at=server.discovered_at,
        server_info=server.server_info,
        resources_count=server.resources_count,
        prompts_count=server.prompts_count,
        tools=ToolCounts(total=counts[0], enabled=counts[1], pending_review=counts[2]),
        created_at=server.created_at,
        updated_at=server.updated_at,
    )


def _tool_out(server: McpServer, tool: McpTool) -> ToolOut:
    return ToolOut(
        id=tool.id,
        server_id=server.id,
        server_key=server.key,
        name=tool.name,
        qualified_name=services.qualified(server, tool),
        title=tool.title,
        description=tool.description,
        input_schema=tool.input_schema,
        annotations=tool.annotations,
        suggested_risk=tool.suggested_risk,  # type: ignore[arg-type]
        risk_category=tool.risk_category,  # type: ignore[arg-type]
        approval_required=tool.approval_required,
        requires_approval=needs_approval(tool.risk_category, tool.approval_required),
        permission=permission_for(tool.risk_category),
        enabled=tool.enabled,
        review_state=tool.review_state,  # type: ignore[arg-type]
        missing=tool.missing,
        max_output_bytes=tool.max_output_bytes,
        timeout_seconds=tool.timeout_seconds,
        reviewed_by=tool.reviewed_by,
        reviewed_at=tool.reviewed_at,
        updated_at=tool.updated_at,
    )


# --- stdio allowlist --------------------------------------------------------------------------------------------


@router.get("/stdio-servers", response_model=list[StdioServerOut])
async def stdio_servers(
    request: Request, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[StdioServerOut]:
    """Commands the operator allows the hub to launch over stdio (tenants can only pick among these)."""
    await authorize(request, READ, workspace_id=workspace_id)
    return [
        StdioServerOut(key=key, description=spec.description, command=spec.command, args=spec.args)
        for key, spec in sorted(get_runtime(request).settings.stdio_servers.items())
    ]


# --- servers --------------------------------------------------------------------------------------------------------


@router.get("/servers", response_model=list[ServerOut])
async def list_servers(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[ServerOut]:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    rows = await session.scalars(
        select(McpServer)
        .where(
            McpServer.organization_id == auth.organization_id,
            McpServer.workspace_id == workspace_id,
            McpServer.deleted_at.is_(None),
        )
        .order_by(McpServer.key)
    )
    return [await _server_out(session, s) for s in rows]


@router.post("/servers", response_model=ServerOut, status_code=201)
async def create_server(request: Request, session: Session, body: ServerCreate) -> ServerOut:
    """Register a server, then discover its tools (best effort: a failed discovery is reported on the server)."""
    auth = await authorize(request, MANAGE, workspace_id=body.workspace_id)
    rt = get_runtime(request)
    server = await services.create_server(rt, session, auth, body)
    # A failed discovery is recorded as the server's status and last_error.
    with contextlib.suppress(ProblemError):
        await services.discover_server(rt, server.id, auth)
    await session.refresh(server)
    return await _server_out(session, server)


@router.get("/servers/{server_id}", response_model=ServerOut)
async def get_server(request: Request, session: Session, server_id: uuid.UUID) -> ServerOut:
    server, _ = await owned(request, session, McpServer, server_id, READ)
    return await _server_out(session, server)


@router.patch("/servers/{server_id}", response_model=ServerOut)
async def update_server(
    request: Request, session: Session, server_id: uuid.UUID, body: ServerUpdate
) -> ServerOut:
    server, auth = await owned(request, session, McpServer, server_id, MANAGE)
    await services.update_server(get_runtime(request), session, auth, server, body.changes())
    return await _server_out(session, server)


@router.delete("/servers/{server_id}", status_code=204)
async def delete_server(request: Request, session: Session, server_id: uuid.UUID) -> Response:
    server, auth = await owned(request, session, McpServer, server_id, MANAGE)
    await services.delete_server(session, auth, server)
    return Response(status_code=204)


@router.post("/servers/{server_id}/discover", response_model=ServerOut)
async def discover(request: Request, session: Session, server_id: uuid.UUID) -> ServerOut:
    server, auth = await owned(request, session, McpServer, server_id, MANAGE)
    await services.discover_server(get_runtime(request), server.id, auth)
    await session.refresh(server)
    return await _server_out(session, server)


@router.post("/servers/{server_id}/check", response_model=ServerOut)
async def check(request: Request, session: Session, server_id: uuid.UUID) -> ServerOut:
    server, _ = await owned(request, session, McpServer, server_id, READ)
    await services.check_health(get_runtime(request), server.id)
    await session.refresh(server)
    return await _server_out(session, server)


# --- tools ----------------------------------------------------------------------------------------------------------


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    server_id: uuid.UUID | None = None,
) -> list[ToolOut]:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    query = (
        select(McpServer, McpTool)
        .join(McpTool, McpTool.server_id == McpServer.id)
        .where(
            McpServer.organization_id == auth.organization_id,
            McpServer.workspace_id == workspace_id,
            McpServer.deleted_at.is_(None),
        )
        .order_by(McpServer.key, McpTool.name)
    )
    if server_id is not None:
        query = query.where(McpServer.id == server_id)
    return [_tool_out(server, tool) for server, tool in await session.execute(query)]


@router.get("/tools/catalog", response_model=list[CatalogTool])
async def tool_catalog(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[CatalogTool]:
    """Enabled tools as agents see them. Descriptions come from the servers and are untrusted."""
    auth = await authorize(request, READ, workspace_id=workspace_id)
    rows = await session.execute(
        select(McpServer, McpTool)
        .join(McpTool, McpTool.server_id == McpServer.id)
        .where(
            McpServer.organization_id == auth.organization_id,
            McpServer.workspace_id == workspace_id,
            McpServer.deleted_at.is_(None),
            McpServer.enabled.is_(True),
            McpTool.enabled.is_(True),
            McpTool.missing.is_(False),
        )
        .order_by(McpServer.key, McpTool.name)
    )
    return [
        CatalogTool(
            name=services.qualified(server, tool),
            description=tool.description,
            input_schema=tool.input_schema,
            risk_category=tool.risk_category,  # type: ignore[arg-type]
            requires_approval=needs_approval(tool.risk_category, tool.approval_required),
            permission=permission_for(tool.risk_category),
        )
        for server, tool in rows
    ]


@router.get("/tools/{tool_id}", response_model=ToolOut)
async def get_tool(request: Request, session: Session, tool_id: uuid.UUID) -> ToolOut:
    tool, _ = await owned(request, session, McpTool, tool_id, READ)
    server = await session.get(McpServer, tool.server_id)
    if server is None or server.deleted_at is not None:
        raise not_found()
    return _tool_out(server, tool)


@router.patch("/tools/{tool_id}", response_model=ToolOut)
async def update_tool(
    request: Request, session: Session, tool_id: uuid.UUID, body: ToolUpdate
) -> ToolOut:
    """Review a tool: confirm its risk category, set its approval policy, and enable or disable it."""
    tool, auth = await owned(request, session, McpTool, tool_id, MANAGE)
    server = await session.get(McpServer, tool.server_id)
    if server is None or server.deleted_at is not None:
        raise not_found()
    await services.update_tool(session, auth, tool, body.changes())
    return _tool_out(server, tool)


@router.post(
    "/tools/invoke",
    response_model=InvokeResult,
    responses={
        409: {
            "description": "`approval_required` (with `approval`), `tool_disabled`, or an approval problem."
        }
    },
)
async def invoke(request: Request, body: InvokeRequest) -> InvokeResult:
    """Call a tool for the caller (a person, an API key, or an agent's delegation token).

    Read-only tools need `tool:execute_read`; all others `tool:execute_write`. External writes, privileged, and
    destructive tools (and internal writes when configured) first answer `409 approval_required`; repeat the
    call with `approval_id` once an approver has approved these exact arguments.
    """
    auth = await authorize_any(request, body.workspace_id)
    return await services.invoke(get_runtime(request), auth, extract_credential(request), body)


async def authorize_any(request: Request, workspace_id: uuid.UUID) -> AuthContext:
    """Authenticate within the workspace; the tool's own permission is checked once the tool is known."""
    rt = get_runtime(request)
    auth = await rt.authorizer.authorize(
        extract_credential(request), organization_id=None, workspace_id=workspace_id
    )
    if auth.workspace_id != workspace_id:
        raise not_found()
    return auth


# --- invocation records ---------------------------------------------------------------------------------------------


@router.get("/invocations", response_model=InvocationPage)
async def list_invocations(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    execution_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> InvocationPage:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    query = select(ToolInvocation).where(
        ToolInvocation.organization_id == auth.organization_id,
        ToolInvocation.workspace_id == workspace_id,
    )
    if execution_id is not None:
        query = query.where(ToolInvocation.execution_id == execution_id)
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.scalars(
        query.order_by(ToolInvocation.created_at.desc()).limit(limit).offset(offset)
    )
    return InvocationPage(
        count=count,
        results=[
            InvocationOut(
                id=r.id,
                tool=r.tool,
                risk_category=r.risk_category,
                principal_type=r.principal_type,
                principal_id=r.principal_id,
                acting_service=r.acting_service,
                execution_id=r.execution_id,
                action_hash=r.action_hash,
                approval_id=r.approval_id,
                status=r.status,
                error_code=r.error_code,
                duration_ms=r.duration_ms,
                output_bytes=r.output_bytes,
                truncated=r.truncated,
                created_at=r.created_at,
            )
            for r in rows
        ],
    )
