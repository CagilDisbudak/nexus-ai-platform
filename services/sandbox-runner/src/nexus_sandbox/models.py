"""Sandbox runner schema (database `nexus_sandbox`). Every table carries the organization and workspace."""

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
from nexus_sandbox.db import Base
from nexus_service.outbox import OutboxEventMixin

STATUSES = ("creating", "ready", "failed", "destroyed", "expired")
LIVE_STATUSES = ("creating", "ready")
COMMANDS = ("tests", "security_scan", "diff", "commit")
OPERATIONS = ("write", "patch")
_LIVE = "status IN ('creating', 'ready')"


def _uuid(*args: Any, **kwargs: Any) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), *args, **kwargs)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Sandbox(Base):
    """An ephemeral container holding one repository snapshot. At most one live sandbox per execution."""

    __tablename__ = "sandboxes"
    __table_args__ = (
        CheckConstraint(_in("status", STATUSES), name="status"),
        Index(
            "uq_sandboxes_workspace_execution_live",
            "workspace_id",
            "execution_id",
            unique=True,
            postgresql_where=text(f"execution_id IS NOT NULL AND {_LIVE}"),
        ),
        Index("ix_sandboxes_tenant_created", "organization_id", "workspace_id", "created_at"),
        Index("ix_sandboxes_live_expiry", "expires_at", postgresql_where=text(_LIVE)),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    repository_id: Mapped[uuid.UUID] = _uuid()
    version_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    execution_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="creating")
    container_id: Mapped[str | None] = mapped_column(String(128))
    image: Mapped[str] = mapped_column(String(255))
    limits: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    base_commit: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class SandboxRun(Base):
    """One allowlisted command run in a sandbox: exit code, duration, truncated output, parsed results."""

    __tablename__ = "sandbox_runs"
    __table_args__ = (
        CheckConstraint(_in("command", COMMANDS), name="command"),
        Index("ix_sandbox_runs_sandbox_created", "sandbox_id", "created_at"),
        Index("ix_sandbox_runs_tenant", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    sandbox_id: Mapped[uuid.UUID] = _uuid(ForeignKey("sandboxes.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    command: Mapped[str] = mapped_column(String(32))
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    exit_code: Mapped[int | None] = mapped_column(Integer)
    timed_out: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    stdout: Mapped[str] = mapped_column(Text, default="")
    stderr: Mapped[str] = mapped_column(Text, default="")
    stdout_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    stderr_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    results: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FileChange(Base):
    """A file written or patched through the API (path, size, and hash only; never the content)."""

    __tablename__ = "file_changes"
    __table_args__ = (
        CheckConstraint(_in("operation", OPERATIONS), name="operation"),
        Index("ix_file_changes_sandbox_created", "sandbox_id", "created_at"),
        Index("ix_file_changes_tenant", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    sandbox_id: Mapped[uuid.UUID] = _uuid(ForeignKey("sandboxes.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    operation: Mapped[str] = mapped_column(String(16))
    path: Mapped[str] = mapped_column(String(1024))
    # Null when a patch deleted the file.
    size: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID] = _uuid()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )
