"""Enqueue and relay domain events (DIST-002, DIST-003, ADR-0037).

Envelope (DIST-003, docs/architecture/event-contracts.md): `event_id`, `event_type`, `schema_version`, `occurred_at`,
`organization_id`, `workspace_id`, `correlation_id`, `causation_id`, `producer`, `subject` {type, id}, `payload`. Topics are per aggregate type and versioned (`nexus.approvals.v1`); the key is the
aggregate ID, so the events of one aggregate stay ordered within a partition.

Events are written only when Kafka is configured (`NEXUS_KAFKA_BOOTSTRAP`, enterprise profile). Without Kafka nothing
consumes them; the workflow worker then reconciles approvals by polling (ADR-0037).
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import timedelta
from typing import Any, Protocol

import structlog
from django.db import transaction
from django.utils import timezone

from nexus_control.common.context import get_request_context
from nexus_control.config import get_settings
from nexus_control.events.models import DomainEvent

logger = structlog.get_logger(__name__)
PRODUCER = "control-plane"
APPROVALS_TOPIC = "nexus.approvals.v1"
_MAX_BACKOFF_SECONDS = 300


def enabled() -> bool:
    return bool(get_settings().kafka_bootstrap)


def enqueue(
    *,
    topic: str,
    key: object,
    event_type: str,
    organization_id: uuid.UUID,
    subject_type: str,
    payload: dict[str, Any],
    workspace_id: uuid.UUID | None = None,
    schema_version: int = 1,
) -> DomainEvent | None:
    """Add an event to the outbox in the caller's transaction (no-op without Kafka)."""
    if not enabled():
        return None
    event = DomainEvent(topic=topic, key=str(key), event_type=event_type, envelope={})
    event.envelope = {
        "event_id": str(event.id),
        "event_type": event_type,
        "schema_version": schema_version,
        "occurred_at": timezone.now().isoformat(),
        "organization_id": str(organization_id),
        "workspace_id": str(workspace_id) if workspace_id else None,
        "correlation_id": get_request_context().correlation_id,
        "causation_id": None,
        "producer": PRODUCER,
        "subject": {"type": subject_type, "id": str(key)},
        "payload": payload,
    }
    event.save(force_insert=True)
    return event


class Producer(Protocol):
    def produce(self, topic: str, key: str, value: bytes) -> None: ...

    def flush(self, timeout: float) -> int:
        """Wait for delivery; returns the number of messages still undelivered."""
        ...


def relay_once(producer: Producer, *, batch_size: int = 100, flush_timeout: float = 10.0) -> int:
    """Publish due events (oldest first); returns how many were confirmed.

    Rows are locked with SKIP LOCKED, so several relays can run. A batch is marked published only after the broker
    confirmed every message (at least once: a crash after delivery and before the commit republishes, and consumers
    deduplicate). Failures back off exponentially per event.
    """
    now = timezone.now()
    with transaction.atomic():
        events = list(
            DomainEvent.objects.select_for_update(skip_locked=True)
            .filter(published_at__isnull=True, next_attempt_at__lte=now)
            .order_by("created_at", "id")[:batch_size]
        )
        if not events:
            return 0
        errors: dict[uuid.UUID, str] = {}
        for event in events:
            try:
                producer.produce(
                    event.topic,
                    event.key,
                    json.dumps(event.envelope, separators=(",", ":")).encode(),
                )
            except Exception as exc:  # noqa: BLE001 - recorded per event and retried with backoff
                errors[event.id] = f"{type(exc).__name__}: {exc}"[:500]
        undelivered = producer.flush(flush_timeout)
        published = 0
        for event in events:
            error = errors.get(event.id) or (
                f"{undelivered} message(s) not confirmed by the broker." if undelivered else ""
            )
            if error:
                event.attempts += 1
                event.last_error = error
                delay = min(_MAX_BACKOFF_SECONDS, 2**event.attempts) * random.uniform(0.8, 1.2)  # noqa: S311  # nosec B311
                event.next_attempt_at = now + timedelta(seconds=delay)
                event.save(update_fields=["attempts", "last_error", "next_attempt_at"])
            else:
                event.published_at = now
                event.save(update_fields=["published_at"])
                published += 1
    if errors or undelivered:
        logger.warning("domain_events_not_published", failed=len(events) - published)
    return published


def kafka_producer(bootstrap: str) -> Producer:
    """A confluent-kafka producer with idempotence and full acknowledgement."""
    from confluent_kafka import Producer as KafkaProducer

    failures: list[str] = []

    def delivered(error: Any, _message: Any) -> None:
        if error is not None:
            failures.append(str(error))

    inner = KafkaProducer(
        {
            "bootstrap.servers": bootstrap,
            "enable.idempotence": True,
            "acks": "all",
            "client.id": PRODUCER,
            "message.timeout.ms": 30000,
        }
    )

    class _Adapter:
        def produce(self, topic: str, key: str, value: bytes) -> None:
            inner.produce(topic, key=key.encode(), value=value, on_delivery=delivered)
            inner.poll(0)

        def flush(self, timeout: float) -> int:
            remaining = int(inner.flush(timeout))
            failed = len(failures)
            failures.clear()
            return remaining + failed

    return _Adapter()
