"""Approval requests and their append-only decision history (APR-001 to APR-006, ADR-0027).

An approval request binds a human decision to the canonical hash of one exact action. Its payload never
changes after creation, its status moves only from ``pending`` to a final state, and it can be consumed once,
only after approval. Decisions are append-only. These rules are enforced by the services, by model guards, and
by PostgreSQL triggers (migration ``0002``), so the history is immutable to the application.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, NoReturn

from django.conf import settings
from django.db import models
from django.utils import timezone

from nexus_control.common.ids import uuid7


class ImmutableApprovalError(RuntimeError):
    """Raised when code attempts to delete approval history or rewrite a decision."""


class ApprovalStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CHANGES_REQUESTED = "changes_requested", "Changes requested"
    EXPIRED = "expired", "Expired"
    CANCELLED = "cancelled", "Cancelled"


class RiskCategory(models.TextChoices):
    READ_ONLY = "read_only", "Read-only"
    INTERNAL_WRITE = "internal_write", "Internal write"
    EXTERNAL_WRITE = "external_write", "External write"
    PRIVILEGED = "privileged", "Privileged"
    DESTRUCTIVE = "destructive", "Destructive"


class DecisionKind(models.TextChoices):
    REQUESTED = "requested", "Requested"
    APPROVE = "approve", "Approved"
    REJECT = "reject", "Rejected"
    REQUEST_CHANGES = "request_changes", "Changes requested"
    EXPIRE = "expire", "Expired"
    CANCEL = "cancel", "Cancelled"
    CONSUME = "consume", "Consumed"


class DecisionActorType(models.TextChoices):
    USER = "user", "User"
    SERVICE_ACCOUNT = "service_account", "Service account"
    SERVICE = "service", "Platform service"
    SYSTEM = "system", "System"


class ApprovalRequestQuerySet(models.QuerySet["ApprovalRequest"]):
    def delete(self) -> NoReturn:
        raise ImmutableApprovalError("Approval requests cannot be deleted.")


class ApprovalRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(
        "tenancy.Organization", on_delete=models.PROTECT, related_name="approval_requests"
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace", on_delete=models.PROTECT, related_name="approval_requests"
    )
    status = models.CharField(
        max_length=24, choices=ApprovalStatus.choices, default=ApprovalStatus.PENDING
    )
    # {"organization_id", "workspace_id", "server", "tool", "arguments"}; action_hash is its canonical hash.
    action = models.JSONField()
    action_hash = models.CharField(max_length=64)
    tool = models.CharField(max_length=200)
    target_resource = models.CharField(max_length=500, blank=True, default="")
    arguments = models.JSONField()
    expected_effects = models.TextField(max_length=2000, blank=True, default="")
    risk_category = models.CharField(max_length=24, choices=RiskCategory.choices)
    evidence = models.TextField(max_length=4000, blank=True, default="")
    execution_id = models.UUIDField(null=True, blank=True)
    # Null means "not requested by an agent" (the API distinguishes it from an empty key).
    agent_key = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    # Exactly one requester; the API key is recorded when the credential was one.
    requested_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    requested_by_service_account = models.ForeignKey(
        "iam.ServiceAccount", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    requested_by_api_key = models.ForeignKey(
        "iam.APIKey", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    requesting_service = models.CharField(max_length=64)
    required_permission = models.CharField(max_length=64, default="approval:approve")
    separation_of_duties = models.BooleanField(default=True)
    idempotency_key = models.CharField(max_length=255)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    decision_comment = models.TextField(max_length=2000, blank=True, default="")
    consumed_at = models.DateTimeField(null=True, blank=True)
    consumed_by_service = models.CharField(max_length=64, blank=True, default="")

    objects = ApprovalRequestQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "idempotency_key"],
                name="approvals_request_unique_idempotency_key",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        requested_by_user__isnull=False, requested_by_service_account__isnull=True
                    )
                    | models.Q(
                        requested_by_user__isnull=True, requested_by_service_account__isnull=False
                    )
                ),
                name="approvals_request_single_requester",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=ApprovalStatus.values),
                name="approvals_request_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(risk_category__in=RiskCategory.values),
                name="approvals_request_risk_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(action_hash__regex=r"^[0-9a-f]{64}$"),
                name="approvals_request_hash_format",
            ),
            models.CheckConstraint(
                condition=models.Q(consumed_at__isnull=True) | models.Q(status="approved"),
                name="approvals_request_consumed_only_approved",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-created_at"], name="approvals_org_status"
            ),
            models.Index(fields=["workspace", "-created_at"], name="approvals_workspace_recent"),
            models.Index(fields=["execution_id"], name="approvals_execution"),
            models.Index(fields=["status", "expires_at"], name="approvals_due"),
        ]

    def __str__(self) -> str:
        return f"ApprovalRequest({self.pk}, {self.status})"

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise ImmutableApprovalError("Approval requests cannot be deleted.")

    def is_past_expiry(self, now: datetime | None = None) -> bool:
        return self.expires_at <= (now or timezone.now())


class ApprovalDecisionQuerySet(models.QuerySet["ApprovalDecision"]):
    def update(self, **kwargs: Any) -> NoReturn:
        raise ImmutableApprovalError("Approval decisions cannot be updated.")

    def delete(self) -> NoReturn:
        raise ImmutableApprovalError("Approval decisions cannot be deleted.")


class ApprovalDecision(models.Model):
    """One entry of a request's history; never updated or deleted."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    request = models.ForeignKey(ApprovalRequest, on_delete=models.PROTECT, related_name="decisions")
    decision = models.CharField(max_length=24, choices=DecisionKind.choices)
    actor_type = models.CharField(max_length=24, choices=DecisionActorType.choices)
    actor_id = models.CharField(max_length=64, blank=True, default="")
    actor_label = models.CharField(max_length=320, blank=True, default="")
    comment = models.TextField(max_length=2000, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    objects = ApprovalDecisionQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=["request", "created_at"], name="approvals_decision_request")
        ]

    def __str__(self) -> str:
        return f"{self.decision} by {self.actor_type}:{self.actor_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ImmutableApprovalError("Approval decisions cannot be updated.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise ImmutableApprovalError("Approval decisions cannot be deleted.")
