"""Domain events: transactional outbox writes with approval decisions, and the Kafka relay (ADR-0037).

The broker is replaced at the producer boundary; the live relay → Kafka → workflow worker path is verified against
the enterprise profile (TASKS.md, Phase 8 verification).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import transaction
from django.utils import timezone

from nexus_control.approvals import services as approvals
from nexus_control.audit.actors import Actor
from nexus_control.events import services as events
from nexus_control.events.models import DomainEvent
from tests.conftest import Clock
from tests.helpers import create_approval, default_workspace

pytestmark = pytest.mark.django_db


@dataclass
class FakeProducer:
    sent: list[tuple[str, str, bytes]] = field(default_factory=list)
    fail_on_produce: bool = False
    undelivered: int = 0

    def produce(self, topic: str, key: str, value: bytes) -> None:
        if self.fail_on_produce:
            raise BufferError("Local queue full")
        self.sent.append((topic, key, value))

    def flush(self, timeout: float) -> int:
        return self.undelivered


@pytest.fixture
def kafka(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(events, "enabled", lambda: True)


@pytest.fixture
def approval(make_user: Any, make_org: Any) -> Any:
    admin = make_user(email="admin@acme.example")
    organization = make_org(admin, name="Acme")
    return create_approval(organization, default_workspace(organization), admin)


def cancel(approval: Any, reason: str = "Not needed.") -> Any:
    return approvals.cancel_approval(
        approval=approval,
        actor=approvals.DecisionActor.for_service("workflow-worker"),
        audit_actor=Actor.for_service("workflow-worker"),
        reason=reason,
    )


def test_no_events_are_written_without_kafka(approval: Any) -> None:
    cancel(approval)

    assert DomainEvent.objects.count() == 0


@pytest.mark.usefixtures("kafka")
def test_a_decision_writes_one_event_with_the_envelope(approval: Any) -> None:
    cancel(approval, "Superseded.")

    [event] = DomainEvent.objects.all()
    envelope = event.envelope
    assert (event.topic, event.key, event.event_type) == (
        "nexus.approvals.v1",
        str(approval.pk),
        "approval.decided",
    )
    assert envelope["event_id"] == str(event.id)
    assert envelope["event_type"] == "approval.decided"
    assert envelope["subject"] == {"type": "approval", "id": str(approval.pk)}
    assert envelope["workspace_id"] == str(approval.workspace_id)
    assert envelope["causation_id"] is None
    assert envelope["schema_version"] == 1
    assert envelope["producer"] == "control-plane"
    assert envelope["organization_id"] == str(approval.organization_id)
    assert envelope["correlation_id"]
    assert envelope["payload"] == {
        "approval_id": str(approval.pk),
        "workspace_id": str(approval.workspace_id),
        "status": "cancelled",
        "comment": "Superseded.",
        "execution_id": None,
        "tool": "service-desk/create_ticket",
        "requesting_service": approval.requesting_service,
    }


@pytest.mark.usefixtures("kafka")
def test_expiry_also_publishes_the_decision(approval: Any, clock: Clock) -> None:
    clock.advance(hours=2)

    approvals.expire_if_due(approval)

    [event] = DomainEvent.objects.all()
    assert event.envelope["payload"]["status"] == "expired"


@pytest.mark.usefixtures("kafka")
def test_the_event_commits_or_rolls_back_with_the_decision(approval: Any) -> None:
    class AbortError(Exception):
        pass

    def decide_then_fail() -> None:
        with transaction.atomic():
            cancel(approval)
            raise AbortError

    with pytest.raises(AbortError):
        decide_then_fail()

    assert DomainEvent.objects.count() == 0
    approval.refresh_from_db()
    assert approval.status == "pending"


@pytest.mark.usefixtures("kafka")
def test_relay_publishes_each_event_once(approval: Any, make_user: Any, make_org: Any) -> None:
    cancel(approval)
    other_admin = make_user(email="other@globex.example")
    other_org = make_org(other_admin, name="Globex")
    second = create_approval(
        other_org, default_workspace(other_org), other_admin, idempotency_key="b"
    )
    cancel(second)
    producer = FakeProducer()

    assert events.relay_once(producer) == 2
    assert events.relay_once(producer) == 0

    assert [(topic, key) for topic, key, _ in producer.sent] == [
        ("nexus.approvals.v1", str(approval.pk)),
        ("nexus.approvals.v1", str(second.pk)),
    ]
    assert all(event.published_at is not None for event in DomainEvent.objects.all())
    assert json.loads(producer.sent[0][2]) == DomainEvent.objects.get(key=str(approval.pk)).envelope


@pytest.mark.usefixtures("kafka")
@pytest.mark.parametrize("failure", ["produce", "unconfirmed"])
def test_failed_publishing_backs_off_and_is_retried(approval: Any, failure: str) -> None:
    cancel(approval)
    producer = FakeProducer(
        fail_on_produce=failure == "produce", undelivered=int(failure == "unconfirmed")
    )

    assert events.relay_once(producer) == 0

    event = DomainEvent.objects.get()
    assert event.published_at is None
    assert event.attempts == 1
    assert event.last_error
    assert event.next_attempt_at > timezone.now()
    # Not due yet: nothing happens.
    assert events.relay_once(FakeProducer()) == 0
    DomainEvent.objects.update(next_attempt_at=timezone.now())
    assert events.relay_once(FakeProducer()) == 1


def test_relay_command_requires_kafka() -> None:
    with pytest.raises(CommandError, match="NEXUS_KAFKA_BOOTSTRAP"):
        call_command("relay_domain_events", "--once")
