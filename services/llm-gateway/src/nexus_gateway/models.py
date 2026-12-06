"""Persistent entities owned by the LLM gateway."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nexus_common.ids import uuid7
from nexus_gateway.db import Base

PROVIDER_KINDS = (
    "openai",
    "anthropic",
    "gemini",
    "bedrock",
    "ollama",
    "lm_studio",
    "openai_compatible",
    "deterministic",
)
CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
COST_BASES = ("provider_price", "operational_estimate", "none")
Money = Numeric(18, 8)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Provider(TimestampMixin, Base):
    __tablename__ = "providers"
    __table_args__ = (
        UniqueConstraint("organization_id", "name"),
        CheckConstraint(_in("kind", PROVIDER_KINDS), name="kind"),
        CheckConstraint(_in("max_data_classification", CLASSIFICATIONS), name="classification"),
        CheckConstraint("timeout_seconds BETWEEN 1 AND 600", name="timeout"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str | None] = mapped_column(String(500))
    credential_ciphertext: Mapped[str | None] = mapped_column(Text)
    credential_hint: Mapped[str | None] = mapped_column(String(16))
    is_local: Mapped[bool] = mapped_column(Boolean)
    max_data_classification: Mapped[str] = mapped_column(String(16))
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=60)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    models: Mapped[list[ModelDeployment]] = relationship(
        back_populates="provider", cascade="all, delete-orphan", passive_deletes=True
    )


class ModelDeployment(TimestampMixin, Base):
    """A model offered through a provider under an organization-wide alias."""

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("organization_id", "alias"),
        CheckConstraint(_in("cost_basis", COST_BASES), name="cost_basis"),
        CheckConstraint("quality_score BETWEEN 0 AND 100", name="quality"),
        CheckConstraint("max_retries BETWEEN 0 AND 5", name="retries"),
        CheckConstraint(
            "input_cost_per_million >= 0 AND output_cost_per_million >= 0", name="non_negative_cost"
        ),
        CheckConstraint(
            "default_reasoning_effort IN ('none', 'low', 'medium', 'high')", name="reasoning_effort"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("providers.id", ondelete="CASCADE"), index=True
    )
    alias: Mapped[str] = mapped_column(String(64))
    provider_model: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(120))
    supports_streaming: Mapped[bool] = mapped_column(Boolean, default=True)
    supports_tools: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_structured_output: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_vision: Mapped[bool] = mapped_column(Boolean, default=False)
    context_window: Mapped[int] = mapped_column(Integer, default=8192)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=2048)
    input_cost_per_million: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    output_cost_per_million: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    cost_basis: Mapped[str] = mapped_column(String(32), default="none")
    quality_score: Mapped[int] = mapped_column(Integer, default=50)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    rpm_limit: Mapped[int | None] = mapped_column(Integer)
    max_retries: Mapped[int] = mapped_column(Integer, default=2)
    default_reasoning_effort: Mapped[str | None] = mapped_column(String(8))

    provider: Mapped[Provider] = relationship(back_populates="models", lazy="joined")


class Budget(TimestampMixin, Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "scope", "user_id", "period", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint("scope IN ('organization', 'user')", name="scope"),
        CheckConstraint("period IN ('daily', 'monthly', 'total')", name="period"),
        CheckConstraint("limit_usd > 0", name="positive_limit"),
        CheckConstraint(
            "(scope = 'user' AND user_id IS NOT NULL) OR (scope = 'organization' AND user_id IS NULL)",
            name="scope_user",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    scope: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    period: Mapped[str] = mapped_column(String(16))
    limit_usd: Mapped[Decimal] = mapped_column(Money)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class BudgetPeriod(Base):
    """Running totals of one budget for one period; the row that reservations lock."""

    __tablename__ = "budget_periods"
    __table_args__ = (
        UniqueConstraint("budget_id", "period_start"),
        CheckConstraint("spent_usd >= 0 AND reserved_usd >= 0", name="non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    budget_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("budgets.id", ondelete="CASCADE")
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    spent_usd: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    reserved_usd: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BudgetReservation(Base):
    __tablename__ = "budget_reservations"
    __table_args__ = (
        CheckConstraint("status IN ('reserved', 'settled', 'released')", name="status"),
        Index("ix_budget_reservations_open", "created_at", postgresql_where="status = 'reserved'"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    budget_period_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("budget_periods.id", ondelete="CASCADE")
    )
    amount_usd: Mapped[Decimal] = mapped_column(Money)
    actual_usd: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(16), default="reserved")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsageRecord(Base):
    """One gateway request: tokens, cost, latency, routing outcome (no prompt or completion content)."""

    __tablename__ = "usage_records"
    __table_args__ = (
        Index("ix_usage_records_org_time", "organization_id", "created_at"),
        Index(
            "ix_usage_records_org_workspace_time", "organization_id", "workspace_id", "created_at"
        ),
        CheckConstraint("status IN ('success', 'error')", name="status"),
        CheckConstraint(_in("cost_basis", COST_BASES), name="cost_basis"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    workspace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    model_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    model_alias: Mapped[str | None] = mapped_column(String(64))
    provider_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    provider_kind: Mapped[str | None] = mapped_column(String(32))
    provider_model: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16))
    error_type: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    usage_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_usd: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    cost_basis: Mapped[str] = mapped_column(String(32), default="none")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    time_to_first_token_ms: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    fallback_from: Mapped[str | None] = mapped_column(String(64))
    streamed: Mapped[bool] = mapped_column(Boolean, default=False)
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    correlation_id: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(Base):
    """Transactional outbox: rows are written with the state change and relayed asynchronously."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    topic: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
