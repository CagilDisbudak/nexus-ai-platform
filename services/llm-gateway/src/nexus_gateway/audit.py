"""Audit events through a transactional outbox (DIST-002, ADR-0014).

``enqueue_audit_event`` adds an outbox row to the caller's session, so the event commits atomically with the
state change it describes. ``OutboxRelay`` delivers pending rows to the control plane's idempotent ingestion
endpoint with exponential backoff; the control plane deduplicates by event ID, so redelivery is safe.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_common.ids import uuid7
from nexus_common.redaction import sanitize
from nexus_gateway.context import get_request_context
from nexus_gateway.models import OutboxEvent
from nexus_gateway.security.authz import AuthContext

AUDIT_TOPIC = "audit"
_BATCH_SIZE = 50
_MAX_BACKOFF_SECONDS = 300
logger = structlog.get_logger("nexus.outbox")


def enqueue_audit_event(
    session: AsyncSession,
    *,
    action: str,
    auth: AuthContext,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    outcome: str = "success",
    resource_type: str = "",
    resource_id: object = "",
    metadata: dict[str, Any] | None = None,
) -> OutboxEvent:
    context = get_request_context()
    event_id = uuid7()
    payload = {
        "id": str(event_id),
        "occurred_at": datetime.now(UTC).isoformat(),
        "organization_id": str(organization_id),
        "workspace_id": str(workspace_id) if workspace_id else None,
        "actor": auth.actor(),
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id) if resource_id else "",
        "outcome": outcome,
        "correlation_id": context.correlation_id,
        "ip_address": context.client_ip,
        "user_agent": context.user_agent or "",
        "metadata": sanitize(metadata or {}),
    }
    event = OutboxEvent(id=event_id, topic=AUDIT_TOPIC, payload=payload)
    session.add(event)
    return event


class OutboxRelay:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        client: httpx.AsyncClient,
        *,
        control_plane_url: str,
        service_token: str,
        poll_seconds: float,
    ) -> None:
        self._sessions = sessions
        self._client = client
        self._url = control_plane_url.rstrip("/") + "/internal/v1/audit-events"
        self._service_token = service_token
        self._poll_seconds = poll_seconds

    async def relay_once(self) -> int:
        """Deliver one batch; returns the number of events published."""
        now = datetime.now(UTC)
        async with self._sessions() as session, session.begin():
            rows = (
                (
                    await session.execute(
                        select(OutboxEvent)
                        .where(
                            OutboxEvent.topic == AUDIT_TOPIC,
                            OutboxEvent.published_at.is_(None),
                            OutboxEvent.next_attempt_at <= now,
                        )
                        .order_by(OutboxEvent.created_at)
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
