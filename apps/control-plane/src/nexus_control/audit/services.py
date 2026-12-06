"""Recording audit events.

Callers record events inside the same transaction as the state change they describe, so either both
commit or neither does. Denied or failed operations are recorded outside rolled-back transactions.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import structlog
from django.utils import timezone

from nexus_control.audit.actors import Actor
from nexus_control.audit.integrity import compute_hash
from nexus_control.audit.models import AuditEvent, Outcome
from nexus_control.common.context import RequestContext, get_request_context
from nexus_control.common.ids import uuid7
from nexus_control.common.redaction import sanitize

logger = structlog.get_logger("nexus.audit")


def record_event(
    *,
    action: str,
    actor: Actor,
    outcome: Outcome = Outcome.SUCCESS,
    organization_id: uuid.UUID | None = None,
    workspace_id: uuid.UUID | None = None,
    resource_type: str = "",
    resource_id: object = "",
    metadata: dict[str, Any] | None = None,
    execution_id: uuid.UUID | None = None,
    approval_id: uuid.UUID | None = None,
    event_id: uuid.UUID | None = None,
    occurred_at: datetime | None = None,
    context: RequestContext | None = None,
) -> AuditEvent:
    """Record an audit event.

    ``event_id``, ``occurred_at``, and ``context`` are supplied for events produced by other services and
    delivered through their outbox; otherwise they come from the current request.
    """
    context = context or get_request_context()
    fields: dict[str, Any] = {
        "id": event_id or uuid7(),
        "occurred_at": occurred_at or timezone.now(),
        "organization_id": organization_id,
        "workspace_id": workspace_id,
        "actor_type": actor.type.value,
        "actor_id": actor.id,
        "actor_label": actor.label[:320],
        "action": action,
        "resource_type": resource_type,
        "resource_id": str(resource_id) if resource_id else "",
        "outcome": outcome.value,
        "correlation_id": context.correlation_id,
        "execution_id": execution_id,
        "approval_id": approval_id,
        "ip_address": context.client_ip,
        "user_agent": (context.user_agent or "")[:512],
        "metadata": sanitize(metadata or {}),
    }
    fields["integrity_hash"] = compute_hash(fields)
    event = AuditEvent(**fields)
    event.save()
    logger.info(
        "audit_event",
        action=action,
        outcome=outcome.value,
        organization_id=str(organization_id) if organization_id else None,
        resource_type=resource_type or None,
        resource_id=fields["resource_id"] or None,
        actor_type=actor.type.value,
    )
    return event
