"""Audit events through a transactional outbox (DIST-002, ADR-0014).

Each service owns an outbox table built from ``OutboxEventMixin``. ``enqueue_audit_event`` adds a row to the
caller's session (async API sessions or sync worker sessions), so the event commits atomically with the state
change it describes. ``OutboxRelay`` delivers pending rows to the control plane's idempotent ingestion endpoint
with exponential backoff; the control plane deduplicates by event ID, so redelivery is safe.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
import structlog
from sqlalchemy import DateTime, Integer, String, func, select
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, Session, mapped_column

from nexus_common.ids import uuid7
from nexus_common.redaction import sanitize
from nexus_service.authz import AuthContext
from nexus_service.context import get_request_context

AUDIT_TOPIC = "audit"
_BATCH_SIZE = 50
_MAX_BACKOFF_SECONDS = 300
logger = structlog.get_logger("nexus.outbox")


class OutboxEventMixin:
    """Columns of an outbox table; combine with a service's declarative base and add a pending index."""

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


class OutboxModel(Protocol):
    """The constructor and columns ``enqueue_audit_event`` and ``OutboxRelay`` rely on."""

    id: Any
    topic: Any
    payload: Any
    created_at: Any
    next_attempt_at: Any
    attempts: Any
    last_error: Any
    published_at: Any

    def __init__(self, **kwargs: Any) -> None: ...


def system_actor(name: str) -> dict[str, str]:
    """Actor for work a service does on its own behalf (for example a background worker)."""
    return {"type": "system", "id": name, "label": name}


def enqueue_audit_event[M: OutboxModel](
    session: AsyncSession | Session,
    model: type[M],
    *,
    action: str,
    organization_id: uuid.UUID,
    auth: AuthContext | None = None,
    actor: dict[str, str] | None = None,
    workspace_id: uuid.UUID | None = None,
    outcome: str = "success",
    resource_type: str = "",
    resource_id: object = "",
    metadata: dict[str, Any] | None = None,
) -> M:
    """Add an audit event for ``auth`` (a caller) or ``actor`` (for example ``system_actor``)."""
    if auth is None and actor is None:
        raise ValueError("An audit event needs an authenticated caller or an explicit actor.")
    context = get_request_context()
    event_id = uuid7()
    payload = {
        "id": str(event_id),
        "occurred_at": datetime.now(UTC).isoformat(),
        "organization_id": str(organization_id),
        "workspace_id": str(workspace_id) if workspace_id else None,
        "actor": auth.actor() if auth is not None else actor,
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id) if resource_id else "",
        "outcome": outcome,
        "correlation_id": context.correlation_id,
        "ip_address": context.client_ip,
        "user_agent": context.user_agent or "",
        "metadata": sanitize(metadata or {}),
    }
    event = model(id=event_id, topic=AUDIT_TOPIC, payload=payload)
    session.add(event)
    return event


class OutboxRelay:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        model: type[OutboxModel],
        client: httpx.AsyncClient,
        *,
        control_plane_url: str,
        service_token: str,
        poll_seconds: float,
    ) -> None:
        self._sessions = sessions
        self._model: Any = model
        self._client = client
        self._url = control_plane_url.rstrip("/") + "/internal/v1/audit-events"
        self._service_token = service_token
        self._poll_seconds = poll_seconds

    async def relay_once(self) -> int:
        """Deliver one batch; returns the number of events published."""
        model = self._model
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            rows: list[Any] = list(
                (
                    await session.execute(
                        select(model)
                        .where(
                            model.topic == AUDIT_TOPIC,
                            model.published_at.is_(None),
                            model.next_attempt_at <= now,
                        )
                        .order_by(model.created_at)
                        .limit(_BATCH_SIZE)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            if not rows:
                return 0
            try:
                response = await self._client.post(
                    self._url,
                    json={"events": [row.payload for row in rows]},
                    headers={"Authorization": f"Bearer {self._service_token}"},
                    timeout=10.0,
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                for row in rows:
                    row.attempts += 1
                    # Jitter spreads redelivery attempts; it has no security purpose.
                    jitter = random.uniform(0.5, 1.0)  # noqa: S311  # nosec B311
                    delay = min(_MAX_BACKOFF_SECONDS, 2**row.attempts) * jitter
                    row.next_attempt_at = now + timedelta(seconds=delay)
                    row.last_error = f"{type(exc).__name__}: {exc}"[:500]
                logger.warning("outbox_delivery_failed", events=len(rows), error=type(exc).__name__)
                return 0
            for row in rows:
                row.published_at = now
            return len(rows)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                published = await self.relay_once()
            except Exception as exc:
                logger.error("outbox_relay_error", error=type(exc).__name__, exc_info=exc)
                published = 0
            if published:
                continue  # drain backlog without waiting
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._poll_seconds)
