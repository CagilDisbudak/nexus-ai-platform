"""MCP hub schema (database `nexus_integrations`). Every table carries the organization and workspace."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_common.ids import uuid7
from nexus_hub.db import Base
from nexus_service.outbox import OutboxEventMixin

RISKS = ("read_only", "internal_write", "external_write", "privileged", "destructive")
TRANSPORTS = ("streamable_http", "stdio")
SERVER_STATUSES = ("unknown", "healthy", "unhealthy")
REVIEW_STATES = ("new", "reviewed", "changed")
INVOCATION_STATUSES = ("completed", "tool_error", "failed", "denied", "approval_required")


def _uuid(*args: Any, **kwargs: Any) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), *args, **kwargs)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class McpServer(TimestampMixin, Base):
    """A registered MCP server. HTTP servers carry a URL; stdio servers name an operator-approved command."""

    __tablename__ = "mcp_servers"
    __table_args__ = (
        CheckConstraint(_in("transport", TRANSPORTS), name="transport"),
        CheckConstraint(_in("status", SERVER_STATUSES), name="status"),
        CheckConstraint(
            "(transport = 'streamable_http' AND url IS NOT NULL AND stdio_server IS NULL)"
            " OR (transport = 'stdio' AND stdio_server IS NOT NULL AND url IS NULL)",
            name="endpoint",
        ),
        Index(
            "uq_mcp_servers_workspace_key_active",
            "workspace_id",
            "key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    key: Mapped[str] = mapped_column(String(48))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    transport: Mapped[str] = mapped_column(String(16))
    url: Mapped[str | None] = mapped_column(String(2000))
    stdio_server: Mapped[str | None] = mapped_column(String(64))
    credential_header: Mapped[str | None] = mapped_column(String(64))
    credential_ciphertext: Mapped[str | None] = mapped_column(Text)
    credential_hint: Mapped[str | None] = mapped_column(String(16))
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    server_info: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    resources_count: Mapped[int] = mapped_column(Integer, default=0)
    prompts_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID] = _uuid()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class McpTool(TimestampMixin, Base):
    """A discovered tool with its policy. New or changed tools stay disabled until an administrator reviews them."""

    __tablename__ = "mcp_tools"
    __table_args__ = (
        CheckConstraint(_in("risk_category", RISKS), name="risk_category"),
        CheckConstraint(_in("suggested_risk", RISKS), name="suggested_risk"),
        CheckConstraint(_in("review_state", REVIEW_STATES), name="review_state"),
        CheckConstraint("NOT enabled OR review_state = 'reviewed'", name="enabled_reviewed"),
        Index("uq_mcp_tools_server_name", "server_id", "name", unique=True),
        Index("ix_mcp_tools_workspace", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    server_id: Mapped[uuid.UUID] = _uuid(ForeignKey("mcp_servers.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(128))
    title: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONB)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    definition_hash: Mapped[str] = mapped_column(String(64))
    suggested_risk: Mapped[str] = mapped_column(String(16))
    risk_category: Mapped[str] = mapped_column(String(16))
    approval_required: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    review_state: Mapped[str] = mapped_column(String(16), default="new")
    missing: Mapped[bool] = mapped_column(Boolean, default=False)
    max_output_bytes: Mapped[int | None] = mapped_column(Integer)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    reviewed_by: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ToolInvocation(Base):
    """One attempted tool call and its outcome (no raw output is stored)."""

    __tablename__ = "tool_invocations"
    __table_args__ = (
        CheckConstraint(_in("status", INVOCATION_STATUSES), name="status"),
        Index(
            "ix_tool_invocations_tenant_created", "organization_id", "workspace_id", "created_at"
        ),
        Index("ix_tool_invocations_execution", "execution_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    tool_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("mcp_tools.id", ondelete="SET NULL"), nullable=True
    )
    tool: Mapped[str] = mapped_column(String(200))
    risk_category: Mapped[str] = mapped_column(String(16))
    principal_type: Mapped[str] = mapped_column(String(32))
    principal_id: Mapped[uuid.UUID] = _uuid()
    api_key_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    acting_service: Mapped[str | None] = mapped_column(String(64))
    execution_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    call_key: Mapped[str | None] = mapped_column(String(128))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB)
    action_hash: Mapped[str] = mapped_column(String(64))
    approval_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    status: Mapped[str] = mapped_column(String(24))
    error_code: Mapped[str | None] = mapped_column(String(64))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    output_bytes: Mapped[int] = mapped_column(Integer, default=0)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )
