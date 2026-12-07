"""Domain events from Kafka: consumption with processed-event records, dead letters, and replay (DIST-002,
DIST-003, DIST-006, ADR-0037).

The worker consumes `nexus.approvals.v1` (key: approval ID). An event is applied at most once in effect: its ID is
inserted into `processed_events` in the same transaction that records its outcome, and a redelivered event with a
known ID is acknowledged without being applied again. An event that keeps failing after `kafka_max_attempts`
attempts (or is malformed) is stored as a dead letter with the reason and every attempt, and its offset is
committed so the partition keeps moving. Dead letters are replayed only on request by someone holding
`workflow:manage` in the event's workspace, and only if the event was never processed.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import cast, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_service.authz import AuthContext
from nexus_service.outbox import enqueue_audit_event
from nexus_workflows.engine import Engine
from nexus_workflows.metrics import EVENTS, KAFKA_LAG
from nexus_workflows.models import DeadLetter, OutboxEvent, ProcessedEvent

logger = structlog.get_logger(__name__)
APPROVALS_TOPIC = "nexus.approvals.v1"
ENVELOPE = (
    "event_id",
    "event_type",
    "schema_version",
    "occurred_at",
    "organization_id",
    "producer",
    "payload",
)
SUPPORTED = {("approval.decided", 1)}


class InvalidEventError(ValueError):
    pass


class NotWaitingError(RuntimeError):
    pass


def parse(raw: bytes | str) -> dict[str, Any]:
    """A DIST-003 envelope, or `InvalidEventError`."""
    try:
        event = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise InvalidEventError("The event is not JSON.") from exc
    if not isinstance(event, dict) or any(key not in event for key in ENVELOPE):
        raise InvalidEventError("The event lacks envelope fields.")
    if (event["event_type"], event["schema_version"]) not in SUPPORTED:
        raise InvalidEventError(
            f"Unsupported event {event['event_type']} v{event['schema_version']}."
        )
    if not isinstance(event["payload"], dict):
        raise InvalidEventError("The payload must be an object.")
    return event


async def _apply(engine: Engine, event: dict[str, Any]) -> None:
    payload = event["payload"]
    outcome = await engine.deliver_decision(
        uuid.UUID(str(payload["approval_id"])), str(payload["status"]), payload.get("comment")
    )
    if outcome == "not_waiting":
        # The process is active but not at its message event yet: try again (then dead-letter; the approval
        # sweep also reconciles it).
        raise NotWaitingError(
            f"The process of approval {payload['approval_id']} is not waiting for it."
        )


async def _processed(sessions: async_sessionmaker[AsyncSession], event_id: str) -> bool:
    async with sessions() as session:
        return await session.get(ProcessedEvent, event_id) is not None


async def handle(
    engine: Engine,
    sessions: async_sessionmaker[AsyncSession],
    raw: bytes | str,
    *,
    topic: str,
    key: str = "",
    max_attempts: int = 5,
    backoff_seconds: float = 0.5,
) -> str:
    """Apply one event: "applied", "duplicate", or "dead_lettered"."""
    try:
        event = parse(raw)
    except InvalidEventError as exc:
        text = raw if isinstance(raw, str) else raw.decode(errors="replace")
        await _dead_letter(sessions, topic, key, {"raw": text[:100_000]}, str(exc), [])
        return "dead_lettered"
    event_id = str(event["event_id"])
    if await _processed(sessions, event_id):
        return "duplicate"
    history: list[dict[str, Any]] = []
    for attempt in range(1, max_attempts + 1):
        try:
            await _apply(engine, event)
        except Exception as exc:  # noqa: BLE001 - recorded; after the last attempt it is dead-lettered
            history.append(
                {"at": datetime.now(UTC).isoformat(), "attempt": attempt, "error": repr(exc)[:500]}
            )
            logger.warning(
                "event_attempt_failed", event_id=event_id, attempt=attempt, error=repr(exc)[:200]
            )
            await asyncio.sleep(backoff_seconds * 2 ** (attempt - 1))
            continue
        async with sessions() as session, session.begin():
            await session.execute(
                insert(ProcessedEvent)
                .values(event_id=event_id, topic=topic)
                .on_conflict_do_nothing()
            )
        return "applied"
    await _dead_letter(sessions, topic, key, event, history[-1]["error"], history, _scope(event))
    return "dead_lettered"


async def _dead_letter(
    sessions: async_sessionmaker[AsyncSession],
    topic: str,
    key: str,
    payload: dict[str, Any],
    reason: str,
    history: list[dict[str, Any]],
    scope: tuple[uuid.UUID | None, uuid.UUID | None] = (None, None),
) -> None:
    async with sessions() as session, session.begin():
        session.add(
            DeadLetter(
                source="kafka",
                topic=topic,
                key=key[:200],
                organization_id=scope[0],
                workspace_id=scope[1],
                payload=payload,
                reason=reason[:1000],
                history=history,
            )
        )
    logger.error("event_dead_lettered", topic=topic, key=key, reason=reason[:200])


def _scope(event: dict[str, Any]) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    def as_uuid(value: Any) -> uuid.UUID | None:
        try:
            return uuid.UUID(str(value)) if value else None
        except ValueError:
            return None

    return as_uuid(event.get("organization_id")), as_uuid(
        event.get("workspace_id") or event["payload"].get("workspace_id")
    )


async def replay(
    engine: Engine,
    sessions: async_sessionmaker[AsyncSession],
    letter: DeadLetter,
    auth: AuthContext,
) -> str:
    """Replay an open dead letter once: "replayed", "already_processed", or "failed" (it stays open).

    The caller has checked `workflow:manage` in the letter's workspace. The outcome is audited.
    """
    try:
        event = parse(json.dumps(letter.payload))
    except InvalidEventError as exc:
        raise ValueError(f"The stored event cannot be replayed: {exc}") from exc
    event_id = str(event["event_id"])
    if await _processed(sessions, event_id):
        await resolve(sessions, letter, "discarded", auth, note="The event was already processed.")
        return "already_processed"
    try:
        await _apply(engine, event)
    except Exception as exc:  # noqa: BLE001 - the dead letter stays open with this attempt recorded
        attempt = {
            "at": datetime.now(UTC).isoformat(),
            "attempt": "replay",
            "error": repr(exc)[:500],
            "by": str(auth.user_id or auth.api_key_id or ""),
        }
        async with sessions() as session, session.begin():
            await session.execute(
                update(DeadLetter)
                .where(DeadLetter.id == letter.id)
                .values(history=DeadLetter.history.op("||")(cast([attempt], JSONB)))
            )
            _audit(
                session,
                letter,
                auth,
                "workflow.dead_letter.replayed",
                "failure",
                {"error": repr(exc)[:200]},
            )
        return "failed"
    async with sessions() as session, session.begin():
        await session.execute(
            insert(ProcessedEvent)
            .values(event_id=event_id, topic=letter.topic)
            .on_conflict_do_nothing()
        )
    await resolve(sessions, letter, "replayed", auth)
    return "replayed"


async def resolve(
    sessions: async_sessionmaker[AsyncSession],
    letter: DeadLetter,
    status: str,
    auth: AuthContext,
    note: str = "",
) -> bool:
    """Close an open dead letter ("replayed" or "discarded"); False when someone else closed it first."""
    actor = str(auth.user_id or auth.api_key_id or "")
    async with sessions() as session, session.begin():
        result = await session.execute(
            update(DeadLetter)
            .where(DeadLetter.id == letter.id, DeadLetter.status == "open")
            .values(status=status, resolved_by=actor[:64], resolved_at=datetime.now(UTC))
            .returning(DeadLetter.id)
        )
        if result.scalar_one_or_none() is None:
            return False
        _audit(
            session,
            letter,
            auth,
            f"workflow.dead_letter.{status}",
            "success",
            {"note": note} if note else {},
        )
    return True


def _audit(
    session: AsyncSession,
    letter: DeadLetter,
    auth: AuthContext,
    action: str,
    outcome: str,
    metadata: dict[str, Any],
) -> None:
    if letter.organization_id is None:
        return
    enqueue_audit_event(
        session,
        OutboxEvent,
        auth=auth,
        action=action,
        organization_id=letter.organization_id,
        workspace_id=letter.workspace_id,
        outcome=outcome,
        resource_type="dead_letter",
        resource_id=letter.id,
        metadata={"topic": letter.topic, "reason": letter.reason[:200], **metadata},
    )


async def consume(
    engine: Engine,
    sessions: async_sessionmaker[AsyncSession],
    bootstrap: str,
    group: str,
    max_attempts: int,
    stop: asyncio.Event,
) -> None:
    """Consume approval events until `stop` is set; offsets are committed after each event is handled."""
    from aiokafka import AIOKafkaConsumer, TopicPartition  # type: ignore[import-untyped]

    consumer = AIOKafkaConsumer(
        APPROVALS_TOPIC,
        bootstrap_servers=bootstrap,
        group_id=group,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    try:
        while not stop.is_set():
            batches = await consumer.getmany(timeout_ms=1000, max_records=50)
            for partition in consumer.assignment():
                highwater = consumer.highwater(partition)
                if highwater is not None:
                    position = await consumer.position(partition)
                    KAFKA_LAG.labels(partition.topic, str(partition.partition), group).set(
                        max(highwater - position, 0)
                    )
            for partition, messages in batches.items():
                for message in messages:
                    outcome = await handle(
                        engine,
                        sessions,
                        message.value or b"",
                        topic=message.topic,
                        key=(message.key or b"").decode(errors="replace"),
                        max_attempts=max_attempts,
                    )
                    EVENTS.labels(message.topic, outcome).inc()
                    await consumer.commit(
                        {TopicPartition(partition.topic, partition.partition): message.offset + 1}
                    )
    finally:
        await consumer.stop()


async def letters(
    sessions: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID, status: str | None = None
) -> list[DeadLetter]:
    """The workspace's most recent dead letters (up to 200), newest first."""
    query = select(DeadLetter).where(DeadLetter.workspace_id == workspace_id)
    if status:
        query = query.where(DeadLetter.status == status)
    async with sessions() as session:
        return list(
            (await session.scalars(query.order_by(DeadLetter.created_at.desc()).limit(200))).all()
        )
