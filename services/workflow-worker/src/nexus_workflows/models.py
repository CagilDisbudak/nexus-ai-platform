"""Workflow worker data (`nexus_workflows`): job results, pending approvals, saga log, processed events, dead letters.

- `JobRecord`: the outcome of one Flowable external job, stored before the job is completed in Flowable. A
  redelivered job (worker crash, lock expiry) replays the stored outcome instead of executing again (BPM-004).
- `PendingApproval`: a Human Approval node waiting for its decision; the sweep (or a Kafka event) correlates the
  decision into Flowable once.
- `SagaStep`: compensation entries of a run, executed in reverse order when the run fails (DIST-007).
- `ProcessedEvent`: IDs of consumed Kafka events (exactly-once effect, DIST-002).
- `DeadLetter`: events and jobs that exhausted their attempts, with the failure reason and retry history, for
  inspection and authorized replay (DIST-006).
- `OutboxEvent`: audit events (dead-letter replays and discards) delivered to the control plane (ADR-0014).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from nexus_common.ids import uuid7
from nexus_service.outbox import OutboxEventMixin
from nexus_workflows.db import Base


def _uuid(**kwargs: Any) -> Any:
    return mapped_column(UUID(as_uuid=True), **kwargs)


class JobRecord(Base):
    __tablename__ = "job_records"
    __table_args__ = (Index("ix_job_records_run", "run_id", "element_id"),)

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[uuid.UUID] = _uuid()
    process_instance_id: Mapped[str] = mapped_column(String(64))
    element_id: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str] = mapped_column(String(64))
    # "succeeded", "failed" (error routed or run failed), or "waiting" (an approval is pending).
    status: Mapped[str] = mapped_column(String(16))
    variables: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PendingApproval(Base):
    __tablename__ = "pending_approvals"
    __table_args__ = (
        UniqueConstraint("run_id", "element_id"),
        Index("ix_pending_status", "status"),
    )

    approval_id: Mapped[uuid.UUID] = _uuid(primary_key=True)
    run_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    process_instance_id: Mapped[str] = mapped_column(String(64))
    element_id: Mapped[str] = mapped_column(String(64))
    # "pending" until the decision is correlated into Flowable ("correlated"), or "abandoned" (run ended).
    status: Mapped[str] = mapped_column(String(16), default="pending")
    decision: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    correlated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SagaStep(Base):
    __tablename__ = "saga_steps"
    __table_args__ = (Index("ix_saga_run", "run_id", "id"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    run_id: Mapped[uuid.UUID] = _uuid()
    element_id: Mapped[str] = mapped_column(String(64))
    # What the step did and how to undo it: kind in "cancel_execution", "destroy_sandbox", "cancel_approval",
    # "cancel_evaluation", or "irreversible" (reported, never undone).
    kind: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(500))
    # "recorded", "compensated", "compensation_failed", or "irreversible_reported".
    status: Mapped[str] = mapped_column(String(32), default="recorded")
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProcessedEvent(Base):
    __tablename__ = "processed_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    topic: Mapped[str] = mapped_column(String(200))
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DeadLetter(Base):
    __tablename__ = "dead_letters"
    __table_args__ = (Index("ix_dead_letters_status", "status", "created_at"),)

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    # "kafka" (an event that failed processing) or "job" (a workflow job that exhausted its retries).
    source: Mapped[str] = mapped_column(String(16))
    topic: Mapped[str] = mapped_column(String(200))
    key: Mapped[str] = mapped_column(String(200), default="")
    organization_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    workspace_id: Mapped[uuid.UUID | None] = _uuid(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(1000))
    # [{"at", "error"}] for every failed attempt.
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # "open", "replayed", or "discarded".
    status: Mapped[str] = mapped_column(String(16), default="open")
    resolved_by: Mapped[str | None] = mapped_column(String(64))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )
