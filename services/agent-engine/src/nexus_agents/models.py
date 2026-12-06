"""Agent engine data model (`nexus_agents`).

Agents and skills are versioned and versions are immutable; executions reference the exact agent version they
run. Every row carries `organization_id` and `workspace_id`. LangGraph checkpoint tables live in the same
database but are owned by the checkpointer (created by `nexus-agents migrate`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_agents.db import Base
from nexus_common.ids import uuid7
from nexus_service.outbox import OutboxEventMixin

STATUSES = (
    "CREATED",
    "QUEUED",
    "RUNNING",
    "WAITING_FOR_TOOL",
    "WAITING_FOR_APPROVAL",
    "PAUSED",
    "RETRYING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    "TIMED_OUT",
)
TERMINAL = frozenset({"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"})
Money = Numeric(18, 8)


def _uuid(*args: Any, **kwargs: Any) -> Any:
    return mapped_column(UUID(as_uuid=True), *args, **kwargs)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Agent(TimestampMixin, Base):
    __tablename__ = "agents"
    __table_args__ = (
        Index(
            "uq_agents_workspace_key_active",
            "workspace_id",
            "key",
            unique=True,
            postgresql_where="archived_at IS NULL",
        ),
        Index("ix_agents_tenant", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(1000), default="")
    current_version_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("agent_versions.id", ondelete="SET NULL", use_alter=True)
    )
    latest_version_number: Mapped[int] = mapped_column(Integer, default=0)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()


class AgentVersion(Base):
    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    agent_id: Mapped[uuid.UUID] = _uuid(ForeignKey("agents.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    notes: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Skill(TimestampMixin, Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(1000), default="")
    latest_version_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("skill_versions.id", ondelete="SET NULL", use_alter=True)
    )
    created_by: Mapped[uuid.UUID] = _uuid()


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    skill_id: Mapped[uuid.UUID] = _uuid(ForeignKey("skills.id", ondelete="CASCADE"))
    version: Mapped[str] = mapped_column(String(32))
    skill_md: Mapped[str] = mapped_column(Text)
    instructions: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB)
    allowed_tools: Mapped[list[str]] = mapped_column(JSONB)
    security_classification: Mapped[str] = mapped_column(String(16))
    input_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    files: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Execution(TimestampMixin, Base):
    __tablename__ = "executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CREATED', 'QUEUED', 'RUNNING', 'WAITING_FOR_TOOL', 'WAITING_FOR_APPROVAL', 'PAUSED', "
            "'RETRYING', 'COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT')",
            name="status",
        ),
        Index("ix_executions_tenant_created", "organization_id", "workspace_id", "created_at"),
        Index("ix_executions_root", "root_execution_id"),
        Index("ix_executions_status_heartbeat", "status", "heartbeat_at"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    agent_id: Mapped[uuid.UUID] = _uuid(ForeignKey("agents.id", ondelete="RESTRICT"))
    agent_version_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("agent_versions.id", ondelete="RESTRICT")
    )
    parent_execution_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("executions.id", ondelete="CASCADE")
    )
    root_execution_id: Mapped[uuid.UUID] = _uuid()
    depth: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="CREATED")
    task: Mapped[str] = mapped_column(Text)
    output: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(1000))
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    token_budget: Mapped[int | None] = mapped_column(Integer)
    cost_budget_usd: Mapped[Decimal | None] = mapped_column(Money)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    requested_by: Mapped[uuid.UUID] = _uuid()
    api_key_id: Mapped[uuid.UUID | None] = _uuid()
    delegation_ciphertext: Mapped[str | None] = mapped_column(Text)
    delegation_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    granted_permissions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pause_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Inputs shared by the whole tree, for example the repository an SDLC execution works on.
    context: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # When the execution started waiting for a human approval; the wait does not count against its deadline.
    approval_wait_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    skills: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    correlation_id: Mapped[str] = mapped_column(String(128), default="")


class ExecutionEvent(Base):
    """Timeline entries for an execution tree.

    `tx_id` is the ID of the inserting transaction. Concurrent transactions (parallel sub-agents) commit in a
    different order than they draw IDs, so live readers order by `(tx_id, id)` and only read transactions
    older than every transaction still in progress (see `api.executions.committed_events`).
    """

    __tablename__ = "execution_events"
    __table_args__ = (
        Index("ix_execution_events_root_id", "root_execution_id", "id"),
        Index("ix_execution_events_root_tx", "root_execution_id", "tx_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    root_execution_id: Mapped[uuid.UUID] = _uuid()
    execution_id: Mapped[uuid.UUID] = _uuid(ForeignKey("executions.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    tx_id: Mapped[int] = mapped_column(
        BigInteger, server_default=text("(pg_current_xact_id()::text)::bigint")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ToolInvocation(Base):
    """One tool call; `(execution_id, call_key)` is unique so a resumed execution never repeats it."""

    __tablename__ = "tool_invocations"
    __table_args__ = (
        UniqueConstraint("execution_id", "call_key"),
        Index(
            "ix_tool_invocations_waiting",
            "execution_id",
            postgresql_where=text("status = 'waiting_approval'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    execution_id: Mapped[uuid.UUID] = _uuid(ForeignKey("executions.id", ondelete="CASCADE"))
    call_key: Mapped[str] = mapped_column(String(128))
    tool: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB)
    side_effect: Mapped[bool] = mapped_column(Boolean)
    # started | completed | failed | denied | waiting_approval
    status: Mapped[str] = mapped_column(String(16))
    approval_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(1000))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("organization_id", "principal", "key"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    principal: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(255))
    fingerprint: Mapped[str] = mapped_column(String(64))
    execution_id: Mapped[uuid.UUID] = _uuid(ForeignKey("executions.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (Index("ix_artifacts_execution", "execution_id"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    execution_id: Mapped[uuid.UUID] = _uuid(ForeignKey("executions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MemoryRecord(TimestampMixin, Base):
    """Long-term memory. Agent proposals stay `pending` until a person approves them (MEM-004)."""

    __tablename__ = "memory_records"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="status"),
        CheckConstraint("scope IN ('workspace', 'user')", name="scope"),
        CheckConstraint("kind IN ('preference', 'insight', 'summary', 'knowledge')", name="kind"),
        Index("ix_memory_records_tenant_status", "organization_id", "workspace_id", "status"),
        Index("ix_memory_records_search", "search", postgresql_using="gin"),
        Index(
            "uq_memory_records_content",
            "workspace_id",
            "scope",
            "user_id",
            "content_hash",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    scope: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[uuid.UUID | None] = _uuid()
    kind: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16))  # user | agent
    source_execution_id: Mapped[uuid.UUID | None] = _uuid()
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()
    reviewed_by: Mapped[uuid.UUID | None] = _uuid()
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', content)", persisted=True)
    )


class OutboxEvent(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )
