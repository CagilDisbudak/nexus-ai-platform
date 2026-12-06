"""Append-only audit events.

Tenant and actor references are stored as plain values (no foreign keys) so the audit history survives
deletion of the referenced rows. Immutability is enforced three ways: no mutating API, a model/queryset guard,
and a PostgreSQL trigger (migration ``0002``).
"""

from __future__ import annotations

from typing import Any, NoReturn

from django.db import models

from nexus_control.common.ids import uuid7


class ImmutableAuditEventError(RuntimeError):
    """Raised when code attempts to modify or delete an audit event."""


class ActorType(models.TextChoices):
    USER = "user", "User"
    API_KEY = "api_key", "API key"
    SERVICE_ACCOUNT = "service_account", "Service account"
    SERVICE = "service", "Platform service"
    SYSTEM = "system", "System"
    ANONYMOUS = "anonymous", "Anonymous"


class Outcome(models.TextChoices):
    SUCCESS = "success", "Success"
    FAILURE = "failure", "Failure"
    DENIED = "denied", "Denied"


class AuditEventQuerySet(models.QuerySet["AuditEvent"]):
    def update(self, **kwargs: Any) -> NoReturn:
        raise ImmutableAuditEventError("Audit events cannot be updated.")

    def delete(self) -> NoReturn:
        raise ImmutableAuditEventError("Audit events cannot be deleted.")


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    occurred_at = models.DateTimeField()
    organization_id = models.UUIDField(null=True, blank=True)
    workspace_id = models.UUIDField(null=True, blank=True)
    actor_type = models.CharField(max_length=16, choices=ActorType.choices)
    actor_id = models.CharField(max_length=64, blank=True, default="")
    actor_label = models.CharField(max_length=320, blank=True, default="")
    action = models.CharField(max_length=128)
    resource_type = models.CharField(max_length=64, blank=True, default="")
    resource_id = models.CharField(max_length=64, blank=True, default="")
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    correlation_id = models.CharField(max_length=128, blank=True, default="")
    execution_id = models.UUIDField(null=True, blank=True)
    approval_id = models.UUIDField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    integrity_hash = models.CharField(max_length=64)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["organization_id", "-id"], name="audit_org_recent"),
            models.Index(fields=["organization_id", "occurred_at"], name="audit_org_time"),
            models.Index(fields=["organization_id", "action"], name="audit_org_action"),
            models.Index(fields=["actor_id"], name="audit_actor"),
            models.Index(fields=["correlation_id"], name="audit_correlation"),
            models.Index(fields=["resource_type", "resource_id"], name="audit_resource"),
        ]

    def __str__(self) -> str:
        return f"{self.action} ({self.outcome})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ImmutableAuditEventError("Audit events cannot be updated.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise ImmutableAuditEventError("Audit events cannot be deleted.")
