"""Business rules of the hub: registration, discovery, tool policies, and the policy-enforcing tool call."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_common.ids import uuid7
from nexus_hub import connector as mcp
from nexus_hub.connector import Endpoint
from nexus_hub.models import McpServer, McpTool, OutboxEvent, ToolInvocation
from nexus_hub.outbound import ensure_destination_allowed
from nexus_hub.policy import (
    action_hash,
    canonical_action,
    definition_hash,
    needs_approval,
    permission_for,
    suggest_risk,
)
from nexus_hub.runtime import Runtime
from nexus_hub.schemas import InvokeRequest, InvokeResult, ServerCreate
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError
from nexus_service.outbox import enqueue_audit_event, system_actor

logger = structlog.get_logger("nexus.hub")
HUB_ACTOR = system_actor("mcp-hub")
_DESCRIPTION_LIMIT = 4000
_AUDIT_ACTIONS = {
    "completed": "tool.invoked",
    "tool_error": "tool.invoked",
    "failed": "tool.failed",
    "denied": "tool.denied",
    "approval_required": "tool.approval_requested",
}


def qualified(server: McpServer, tool: McpTool) -> str:
    return f"{server.key}/{tool.name}"


def audit(session: AsyncSession, *, auth: AuthContext | None = None, **fields: Any) -> None:
    if auth is None:
        enqueue_audit_event(session, OutboxEvent, actor=HUB_ACTOR, **fields)
    else:
        enqueue_audit_event(session, OutboxEvent, auth=auth, **fields)


def _sanitize(exc: BaseException) -> str:
    """An operator-readable error without secrets (credentials only live in request headers)."""
    message = str(exc).strip() or type(exc).__name__
    if isinstance(exc, ProblemError):
        message = exc.detail
    return f"{type(exc).__name__}: {message}"[:500]


def endpoint_of(rt: Runtime, server: McpServer, timeout: float | None = None) -> Endpoint:
    headers: dict[str, str] = {}
    if server.credential_ciphertext and server.credential_header:
        headers[server.credential_header] = rt.box.decrypt(
            server.credential_ciphertext, server_id=server.id
        )
    return Endpoint(
        transport=server.transport,
        workspace_id=server.workspace_id,
        timeout_seconds=min(timeout or server.timeout_seconds, rt.settings.max_timeout_seconds),
        url=server.url,
        stdio_server=server.stdio_server,
        headers=headers,
    )


# --- registration ---------------------------------------------------------------------------------------------


async def create_server(
    rt: Runtime, session: AsyncSession, auth: AuthContext, body: ServerCreate
) -> McpServer:
    organization_id, workspace_id, _ = auth.workspace_scope()
    if body.transport == "streamable_http":
        await ensure_destination_allowed(
            body.url or "",
            allow_private=rt.settings.allow_private_networks,
            allow_loopback=rt.settings.allow_loopback,
            require_resolution=False,
        )
    elif body.stdio_server not in rt.settings.stdio_servers:
        raise ProblemError(
            400, "stdio_server_unavailable", "This stdio server is not allowed by the operator."
        )
    existing = await session.scalar(
        select(McpServer.id).where(
            McpServer.workspace_id == workspace_id,
            McpServer.key == body.key,
            McpServer.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise ProblemError(
            409, "server_key_taken", "Another MCP server in this workspace uses this key."
        )
    server = McpServer(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        key=body.key,
        name=body.name,
        description=body.description,
        transport=body.transport,
        url=(body.url or "").rstrip("/") or None,
        stdio_server=body.stdio_server,
        timeout_seconds=min(body.timeout_seconds, rt.settings.max_timeout_seconds),
        created_by=auth.user_id,
    )
    _set_credential(
        rt,
        server,
        body.credential.header if body.credential else None,
        body.credential.value.get_secret_value() if body.credential else None,
    )
    session.add(server)
    audit(
        session,
        auth=auth,
        action="integration.server_created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="mcp_server",
        resource_id=server.id,
        metadata={
            "key": server.key,
            "transport": server.transport,
            "has_credential": bool(body.credential),
        },
    )
    await session.commit()
    return server


def _set_credential(rt: Runtime, server: McpServer, header: str | None, value: str | None) -> None:
    if value is None:
        server.credential_header = None
        server.credential_ciphertext = None
        server.credential_hint = None
        return
    server.credential_header = header or "Authorization"
    server.credential_ciphertext = rt.box.encrypt(value, server_id=server.id)
    server.credential_hint = f"…{value[-4:]}" if len(value) >= 12 else "set"


async def update_server(
    rt: Runtime,
    session: AsyncSession,
    auth: AuthContext,
    server: McpServer,
    changes: dict[str, Any],
) -> McpServer:
    if "url" in changes:
        if server.transport != "streamable_http":
            raise ProblemError(400, "validation_error", "Only Streamable HTTP servers have a URL.")
        await ensure_destination_allowed(
            changes["url"],
            allow_private=rt.settings.allow_private_networks,
            allow_loopback=rt.settings.allow_loopback,
            require_resolution=False,
        )
        server.url = changes["url"].rstrip("/")
    if "credential" in changes:
        if server.transport != "streamable_http":
            raise ProblemError(
                400, "validation_error", "Only Streamable HTTP servers take a credential."
            )
        credential = changes["credential"]
        _set_credential(
            rt,
            server,
            credential["header"] if credential else None,
            credential["value"].get_secret_value() if credential else None,
        )
    for field in ("name", "description", "enabled"):
        if field in changes:
            setattr(server, field, changes[field])
    if "timeout_seconds" in changes:
        server.timeout_seconds = min(changes["timeout_seconds"], rt.settings.max_timeout_seconds)
    audit(
        session,
        auth=auth,
        action="integration.server_updated",
        organization_id=server.organization_id,
        workspace_id=server.workspace_id,
        resource_type="mcp_server",
        resource_id=server.id,
        metadata={"fields": sorted(changes)},
    )
    await session.commit()
    return server


async def delete_server(session: AsyncSession, auth: AuthContext, server: McpServer) -> None:
    server.deleted_at = datetime.now(UTC)
    server.enabled = False
    await session.execute(
        update(McpTool).where(McpTool.server_id == server.id).values(enabled=False)
    )
    audit(
        session,
        auth=auth,
        action="integration.server_deleted",
        organization_id=server.organization_id,
        workspace_id=server.workspace_id,
        resource_type="mcp_server",
        resource_id=server.id,
        metadata={"key": server.key},
    )
    await session.commit()


# --- discovery and health ---------------------------------------------------------------------------------------


async def discover_server(
    rt: Runtime, server_id: uuid.UUID, auth: AuthContext | None = None
) -> McpServer:
    """Fetch the server's tools. New tools stay disabled; changed tools are disabled until reviewed again."""
    async with rt.sessions() as session:
        server = await session.get(McpServer, server_id)
        if server is None or server.deleted_at is not None:
            raise ProblemError(404, "not_found", "Not found.")
        endpoint = endpoint_of(rt, server)
    try:
        async with asyncio.timeout(endpoint.timeout_seconds * 2):
            async with rt.connector.connect(endpoint) as client:
                found = await mcp.discover(client)
    except Exception as exc:
        async with rt.sessions() as session, session.begin():
            row = await session.get(McpServer, server_id)
            if row is not None:
                row.status = "unhealthy"
                row.last_error = _sanitize(exc)
                row.last_checked_at = datetime.now(UTC)
        raise ProblemError(
            502, "server_unavailable", f"Discovery failed: {_sanitize(exc)}"
        ) from exc

    async with rt.sessions() as session, session.begin():
        server = await session.get(McpServer, server_id, with_for_update=True)
        if server is None:
            raise ProblemError(404, "not_found", "Not found.")
        rows = {
            t.name: t
            for t in (await session.scalars(select(McpTool).where(McpTool.server_id == server.id)))
        }
        seen: set[str] = set()
        changed: list[str] = []
        added: list[str] = []
        for tool in found.tools:
            seen.add(tool.name)
            description = tool.description[:_DESCRIPTION_LIMIT]
            digest = definition_hash(description, tool.input_schema, tool.annotations)
            suggested = suggest_risk(tool.annotations)
            existing = rows.get(tool.name)
            if existing is None:
                session.add(
                    McpTool(
                        id=uuid7(),
                        organization_id=server.organization_id,
                        workspace_id=server.workspace_id,
                        server_id=server.id,
                        name=tool.name,
                        title=tool.title,
                        description=description,
                        input_schema=tool.input_schema,
                        annotations=tool.annotations,
                        definition_hash=digest,
                        suggested_risk=suggested,
                        risk_category=suggested,
                        enabled=False,
                        review_state="new",
                    )
                )
                added.append(tool.name)
                continue
            existing.missing = False
            if existing.definition_hash != digest:
                existing.title = tool.title
                existing.description = description
                existing.input_schema = tool.input_schema
                existing.annotations = tool.annotations
                existing.definition_hash = digest
                existing.suggested_risk = suggested
                if existing.review_state != "new":
                    existing.review_state = "changed"
                existing.enabled = False
                changed.append(tool.name)
        removed = [name for name, row in rows.items() if name not in seen and not row.missing]
        for name in removed:
            rows[name].missing = True
            rows[name].enabled = False
        server.status = "healthy"
        server.last_error = None
        server.last_checked_at = server.discovered_at = datetime.now(UTC)
        server.server_info = found.server_info
        server.resources_count = found.resources_count
        server.prompts_count = found.prompts_count
        audit(
            session,
            auth=auth,
            action="integration.tools_discovered",
            organization_id=server.organization_id,
            workspace_id=server.workspace_id,
            resource_type="mcp_server",
            resource_id=server.id,
            metadata={"added": added, "changed": changed, "removed": removed},
        )
    return server


async def check_health(rt: Runtime, server_id: uuid.UUID) -> McpServer:
    async with rt.sessions() as session:
        server = await session.get(McpServer, server_id)
        if server is None or server.deleted_at is not None:
            raise ProblemError(404, "not_found", "Not found.")
        endpoint = endpoint_of(rt, server, timeout=min(server.timeout_seconds, 15))
    error: str | None = None
    try:
        async with asyncio.timeout(endpoint.timeout_seconds * 2):
            async with rt.connector.connect(endpoint) as client:
                # `ping` is gone from the 2026-07-28 protocol; listing tools is the lightest universal call.
                await client.list_tools()
    except Exception as exc:  # noqa: BLE001 - recorded as the server's health
        error = _sanitize(exc)
    async with rt.sessions() as session, session.begin():
        row = await session.get(McpServer, server_id)
        if row is None:
            raise ProblemError(404, "not_found", "Not found.")
        row.status = "unhealthy" if error else "healthy"
        row.last_error = error
        row.last_checked_at = datetime.now(UTC)
    return row


# --- tool policy --------------------------------------------------------------------------------------------------


async def update_tool(
    session: AsyncSession, auth: AuthContext, tool: McpTool, changes: dict[str, Any]
) -> McpTool:
    before = {
        "enabled": tool.enabled,
        "risk_category": tool.risk_category,
        "approval_required": tool.approval_required,
    }
    for field in ("risk_category", "approval_required", "max_output_bytes", "timeout_seconds"):
        if field in changes:
            setattr(tool, field, changes[field])
    if changes.get("enabled") is True:
        if tool.missing:
            raise ProblemError(409, "tool_missing", "The server no longer offers this tool.")
        try:
            Draft202012Validator.check_schema(tool.input_schema)
        except SchemaError as exc:
            raise ProblemError(
                409, "invalid_tool_schema", f"The tool's input schema is invalid: {exc.message}"
            ) from exc
        tool.enabled = True
        tool.review_state = "reviewed"
        tool.reviewed_by = auth.user_id
        tool.reviewed_at = datetime.now(UTC)
    elif changes.get("enabled") is False:
        tool.enabled = False
    audit(
        session,
        auth=auth,
        action="integration.tool_updated",
        organization_id=tool.organization_id,
        workspace_id=tool.workspace_id,
        resource_type="mcp_tool",
        resource_id=tool.id,
        metadata={
            "tool": tool.name,
            "before": before,
            "after": {
                "enabled": tool.enabled,
                "risk_category": tool.risk_category,
                "approval_required": tool.approval_required,
            },
        },
    )
    await session.commit()
    return tool


async def resolve_tool(
    session: AsyncSession, workspace_id: uuid.UUID, name: str
) -> tuple[McpServer, McpTool] | None:
    server_key, _, tool_name = name.partition("/")
    row = (
        await session.execute(
            select(McpServer, McpTool)
            .join(McpTool, McpTool.server_id == McpServer.id)
            .where(
                McpServer.workspace_id == workspace_id,
                McpServer.key == server_key,
                McpServer.deleted_at.is_(None),
                McpTool.name == tool_name,
            )
        )
    ).first()
    return (row[0], row[1]) if row else None


# --- invocation -------------------------------------------------------------------------------------------------


async def _record(
    rt: Runtime,
    auth: AuthContext,
    body: InvokeRequest,
    tool: McpTool | None,
    risk: str,
    digest: str,
    *,
    status: str,
    error_code: str | None = None,
    approval_id: uuid.UUID | None = None,
    outcome: mcp.CallOutcome | None = None,
) -> uuid.UUID:
    invocation_id = uuid7()
    organization_id, workspace_id, _ = auth.workspace_scope()
    async with rt.sessions() as session, session.begin():
        session.add(
            ToolInvocation(
                id=invocation_id,
                organization_id=organization_id,
                workspace_id=workspace_id,
                tool_id=tool.id if tool else None,
                tool=body.tool,
                risk_category=risk,
                principal_type=(
                    "service_account"
                    if auth.subject_type == "service_account"
                    else auth.principal_type
                ),
                principal_id=auth.user_id,
                api_key_id=auth.api_key_id,
                acting_service=auth.acting_service,
                execution_id=body.context.execution_id,
                call_key=body.context.call_key,
                arguments=body.arguments,
                action_hash=digest,
                approval_id=approval_id,
                status=status,
                error_code=error_code,
                duration_ms=outcome.duration_ms if outcome else 0,
                output_bytes=outcome.output_bytes if outcome else 0,
                truncated=outcome.truncated if outcome else False,
            )
        )
        audit(
            session,
            auth=auth,
            action=_AUDIT_ACTIONS[status],
            organization_id=organization_id,
            workspace_id=workspace_id,
            resource_type="tool_invocation",
            resource_id=invocation_id,
            outcome={
                "completed": "success",
                "denied": "denied",
                "approval_required": "success",
            }.get(status, "failure"),
            metadata={
                "tool": body.tool,
                "risk_category": risk,
                "action_hash": digest,
                "approval_id": str(approval_id) if approval_id else None,
                "execution_id": str(body.context.execution_id)
                if body.context.execution_id
                else None,
                "acting_service": auth.acting_service,
                "error_code": error_code,
                "status": status,
            },
        )
    return invocation_id


async def invoke(
    rt: Runtime, auth: AuthContext, credential: str, body: InvokeRequest
) -> InvokeResult:
    """Authorize, validate, apply the approval policy, call the tool, and record the outcome."""
    organization_id, workspace_id, _ = auth.workspace_scope()
    async with rt.sessions() as session:
        found = await resolve_tool(session, workspace_id, body.tool)
    if found is None:
        raise ProblemError(404, "tool_not_found", f"No tool {body.tool!r} in this workspace.")
    server, tool = found
    if not (
        server.enabled and tool.enabled and tool.review_state == "reviewed" and not tool.missing
    ):
        raise ProblemError(409, "tool_disabled", f"The tool {body.tool!r} is not enabled.")
    risk = tool.risk_category
    permission = permission_for(risk)
    action = canonical_action(organization_id, workspace_id, server.key, tool.name, body.arguments)
    digest = action_hash(action)
    if not auth.has(permission):
        await _record(
            rt, auth, body, tool, risk, digest, status="denied", error_code="permission_denied"
        )
        raise ProblemError(403, "permission_denied", f"Calling this tool requires `{permission}`.")
    errors = sorted(Draft202012Validator(tool.input_schema).iter_errors(body.arguments), key=str)
    if errors:
        raise ProblemError(
            400,
            "invalid_arguments",
            "The arguments do not match the tool's input schema.",
            errors=[
                {
                    "field": "/".join(str(p) for p in e.absolute_path) or "arguments",
                    "code": "invalid",
                    "message": e.message[:300],
                }
                for e in errors[:20]
            ],
        )

    approval_id: uuid.UUID | None = None
    if needs_approval(risk, tool.approval_required):
        if body.approval_id is None:
            context = body.context
            key = (
                f"{context.execution_id}:{context.call_key}:{digest}"
                if context.execution_id and context.call_key
                else f"direct:{auth.user_id}:{uuid7()}"
            )
            approval = await rt.approvals.create(
                credential,
                workspace_id=workspace_id,
                idempotency_key=key,
                action=action,
                action_hash=digest,
                tool=body.tool,
                target_resource=f"mcp://{server.key}/{tool.name}",
                arguments=body.arguments,
                expected_effects=(
                    f"{risk.replace('_', ' ').capitalize()} through the MCP server '{server.name}'. Tool "
                    f"description reported by the server (unverified): {tool.description[:600]}"
                ),
                risk_category=risk,
                evidence=context.evidence,
                execution_id=str(context.execution_id) if context.execution_id else None,
                agent_key=context.agent_key,
                expires_in_seconds=rt.settings.approval_ttl_seconds,
            )
            pending_id = uuid.UUID(approval["id"])
            await _record(
                rt,
                auth,
                body,
                tool,
                risk,
                digest,
                status="approval_required",
                approval_id=pending_id,
            )
            raise ProblemError(
                409,
                "approval_required",
                f"Calling {body.tool} ({risk.replace('_', ' ')}) needs an approval of these exact arguments.",
                extra={
                    "approval": {
                        "id": approval["id"],
                        "status": approval["status"],
                        "action_hash": digest,
                        "expires_at": approval.get("expires_at"),
                    }
                },
            )
        try:
            await rt.approvals.consume(body.approval_id, credential, digest)
        except ProblemError as exc:
            await _record(
                rt,
                auth,
                body,
                tool,
                risk,
                digest,
                status="denied",
                error_code=exc.code,
                approval_id=body.approval_id,
            )
            raise
        approval_id = body.approval_id

    timeout = min(tool.timeout_seconds or server.timeout_seconds, rt.settings.max_timeout_seconds)
    limit = tool.max_output_bytes or rt.settings.default_max_output_bytes
    endpoint = endpoint_of(rt, server, timeout=timeout)
    try:
        async with asyncio.timeout(timeout):
            async with rt.connector.connect(endpoint) as client:
                outcome = await mcp.call(client, tool.name, body.arguments, max_output_bytes=limit)
    except TimeoutError as exc:
        await _record(
            rt,
            auth,
            body,
            tool,
            risk,
            digest,
            status="failed",
            error_code="tool_timeout",
            approval_id=approval_id,
        )
        raise ProblemError(
            504, "tool_timeout", f"The tool did not answer within {timeout} seconds."
        ) from exc
    except ProblemError as exc:
        await _record(
            rt,
            auth,
            body,
            tool,
            risk,
            digest,
            status="failed",
            error_code=exc.code,
            approval_id=approval_id,
        )
        raise
    except Exception as exc:
        logger.warning("tool_call_failed", tool=body.tool, error=_sanitize(exc))
        await _record(
            rt,
            auth,
            body,
            tool,
            risk,
            digest,
            status="failed",
            error_code="server_unavailable",
            approval_id=approval_id,
        )
        raise ProblemError(
            502, "server_unavailable", f"The MCP server failed: {_sanitize(exc)}"
        ) from exc

    status = "tool_error" if outcome.is_error else "completed"
    invocation_id = await _record(
        rt, auth, body, tool, risk, digest, status=status, approval_id=approval_id, outcome=outcome
    )
    return InvokeResult(
        invocation_id=invocation_id,
        tool=body.tool,
        risk_category=risk,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        is_error=outcome.is_error,
        content=outcome.text,
        structured=outcome.structured,
        truncated=outcome.truncated,
        output_bytes=outcome.output_bytes,
        duration_ms=outcome.duration_ms,
        approval_id=approval_id,
    )
