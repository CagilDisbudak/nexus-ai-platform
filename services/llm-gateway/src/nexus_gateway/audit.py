"""Gateway audit events, bound to the gateway's outbox table (see ``nexus_service.outbox``, ADR-0014)."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_gateway.models import OutboxEvent
from nexus_service import outbox
from nexus_service.authz import AuthContext

AUDIT_TOPIC = outbox.AUDIT_TOPIC


def enqueue_audit_event(session: AsyncSession, *, auth: AuthContext, **fields: Any) -> OutboxEvent:
    return outbox.enqueue_audit_event(session, OutboxEvent, auth=auth, **fields)


class OutboxRelay(outbox.OutboxRelay):
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], client: httpx.AsyncClient, **kwargs: Any
    ) -> None:
        super().__init__(sessions, OutboxEvent, client, **kwargs)
