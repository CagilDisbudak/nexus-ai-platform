"""Audit trail: immutability (ORM and database), integrity verification, redaction, retention, queries."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import ProgrammingError, connection, transaction
from django.utils import timezone

from nexus_control.audit.actors import Actor
from nexus_control.audit.integrity import compute_hash, verify
from nexus_control.audit.models import AuditEvent, ImmutableAuditEventError
from nexus_control.audit.services import record_event
from nexus_control.common.context import RequestContext, request_context
from nexus_control.common.ids import uuid7

pytestmark = pytest.mark.django_db


def _event(**overrides: Any) -> AuditEvent:
    return record_event(
        action="test.event",
        actor=Actor.system(),
        metadata=overrides.pop("metadata", {}),
        **overrides,
    )


class TestImmutability:
    def test_orm_refuses_updates_and_deletes(self) -> None:
        event = _event()
        event.action = "tampered"
        with pytest.raises(ImmutableAuditEventError):
            event.save()
        with pytest.raises(ImmutableAuditEventError):
            event.delete()
        with pytest.raises(ImmutableAuditEventError):
            AuditEvent.objects.filter(pk=event.pk).update(action="tampered")
        with pytest.raises(ImmutableAuditEventError):
            AuditEvent.objects.filter(pk=event.pk).delete()

    @pytest.mark.parametrize(
        "statement",
        [
            "UPDATE audit_auditevent SET action = 'tampered' WHERE id = %s",
            "DELETE FROM audit_auditevent WHERE id = %s",
        ],
    )
    def test_database_trigger_rejects_raw_sql(self, statement: str) -> None:
        event = _event()
        with (
            pytest.raises(ProgrammingError, match="append-only"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement, [event.pk])
        assert AuditEvent.objects.get(pk=event.pk).action == "test.event"

    def test_purge_bypass_does_not_allow_updates(self) -> None:
        event = _event()
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL nexus.audit_purge = 'on'")
            with pytest.raises(ProgrammingError), transaction.atomic():
                cursor.execute("UPDATE audit_auditevent SET action = 'x' WHERE id = %s", [event.pk])


class TestIntegrity:
    def test_events_carry_request_context_and_verify(self) -> None:
        with request_context(
            RequestContext(correlation_id="req-123", client_ip="203.0.113.7", user_agent="pytest")
        ):
            event = _event(metadata={"count": 3, "nested": {"ok": True}})
        stored = AuditEvent.objects.get(pk=event.pk)
        assert stored.correlation_id == "req-123"
        assert stored.ip_address == "203.0.113.7"
        assert verify(stored)
        call_command("verify_audit_integrity")

    def test_verification_detects_rows_modified_behind_the_application(self) -> None:
        event = _event(metadata={"amount": 10})
        # Simulates a privileged database user bypassing the trigger (a documented limitation).
        with connection.cursor() as cursor:
            cursor.execute(
                "ALTER TABLE audit_auditevent DISABLE TRIGGER audit_auditevent_immutable"
            )
            cursor.execute(
                "UPDATE audit_auditevent SET metadata = '{\"amount\": 1000}' WHERE id = %s",
                [event.pk],
            )
            cursor.execute("ALTER TABLE audit_auditevent ENABLE TRIGGER audit_auditevent_immutable")
        assert not verify(AuditEvent.objects.get(pk=event.pk))
        with pytest.raises(CommandError, match=str(event.pk)):
            call_command("verify_audit_integrity")

    def test_sensitive_metadata_is_redacted(self) -> None:
        event = _event(
            metadata={
                "password": "hunter2",
                "nested": {"api_key": "nxs_x", "Authorization": "Bearer y"},
                "safe": "v",
            }
        )
        stored = AuditEvent.objects.get(pk=event.pk)
        assert stored.metadata == {
            "password": "[REDACTED]",
            "nested": {"api_key": "[REDACTED]", "Authorization": "[REDACTED]"},
            "safe": "v",
        }


def test_purge_removes_only_events_beyond_retention() -> None:
    recent = _event()
    fields: dict[str, Any] = {
        "id": uuid7(),
        "occurred_at": timezone.now() - timedelta(days=500),
        "organization_id": None,
        "workspace_id": None,
        "actor_type": "system",
        "actor_id": "",
        "actor_label": "system",
        "action": "test.old",
        "resource_type": "",
        "resource_id": "",
        "outcome": "success",
        "correlation_id": "old",
        "execution_id": None,
        "approval_id": None,
        "ip_address": None,
        "user_agent": "",
        "metadata": {},
    }
    old = AuditEvent(**fields, integrity_hash=compute_hash(fields))
    old.save()

    call_command("purge_audit_events", "--dry-run")
    assert AuditEvent.objects.filter(pk=old.pk).exists()
    call_command("purge_audit_events", "--days", "400")

    assert not AuditEvent.objects.filter(pk=old.pk).exists()
    assert AuditEvent.objects.filter(pk=recent.pk).exists()


class TestAuditAPI:
    def test_admin_queries_with_filters_and_cursor_pagination(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        client = login(admin).client
        for index in range(5):
            client.post(
                f"/api/v1/organizations/{organization.pk}/workspaces",
                {"name": f"Team {index}"},
                format="json",
            )
        url = f"/api/v1/organizations/{organization.pk}/audit-events"

        first_page = client.get(f"{url}?action=workspace.*&limit=4").json()
        assert len(first_page["results"]) == 4
        assert all(event["action"] == "workspace.created" for event in first_page["results"])
        second_page = client.get(first_page["next"]).json()
        assert len(second_page["results"]) == 2  # 5 created + 1 default workspace
        ids = [e["id"] for e in first_page["results"] + second_page["results"]]
        assert ids == sorted(ids, reverse=True)

        assert client.get(f"{url}?outcome=denied").json()["results"] == []
        assert client.get(f"{url}?outcome=nope").status_code == 400
        assert client.get(f"{url}?occurred_after=yesterday").status_code == 400
        future = (timezone.now() + timedelta(days=1)).isoformat()
        assert client.get(url, {"occurred_after": future}).json()["results"] == []

    def test_audit_requires_audit_read(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, dev, admin=admin)
        response = login(dev).client.get(f"/api/v1/organizations/{organization.pk}/audit-events")
        assert response.status_code == 403
        denied = AuditEvent.objects.get(action="authorization.denied")
        assert denied.metadata["permission"] == "audit:read"
        assert denied.actor_id == str(dev.pk)

    def test_there_are_no_mutating_audit_endpoints(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        client = login(admin).client
        url = f"/api/v1/organizations/{organization.pk}/audit-events"
        assert client.post(url, {"action": "forged"}, format="json").status_code in (403, 405)
        assert client.delete(url).status_code in (403, 405)
        assert not AuditEvent.objects.filter(action="forged").exists()
