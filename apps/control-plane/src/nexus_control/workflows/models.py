"""Workflow definitions, published versions, runs, and feature flags (WF-002, DIST-008, ADR-0036, ADR-0039).

A definition holds the editable draft graph and a `revision` that every update must name (optimistic locking:
a stale revision is a 409 conflict, never a silent overwrite). Publishing validates the draft, compiles it to BPMN,
deploys it to the workflow bridge, and stores an immutable version. A run is one process instance of a version,
started idempotently, executed by Flowable with the starter's delegated permissions.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from nexus_control.common.ids import uuid7


class WorkflowDefinition(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(
        "tenancy.Organization", on_delete=models.CASCADE, related_name="workflows"
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace", on_delete=models.CASCADE, related_name="workflows"
    )
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=1000, blank=True, default="")
    graph = models.JSONField(default=dict)
    # Optimistic locking: incremented by every change; updates must name the revision they read.
    revision = models.PositiveIntegerField(default=1)
    latest_version = models.PositiveIntegerField(default=0)
    template = models.CharField(max_length=64, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "name"],
                condition=Q(deleted_at__isnull=True),
                name="uq_workflow_name_active",
            )
        ]
        indexes = [models.Index(fields=["organization", "workspace", "updated_at"])]

    def __str__(self) -> str:
        return self.name


class WorkflowVersion(models.Model):
    """An immutable published version: the graph, its BPMN, and the Flowable deployment."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    definition = models.ForeignKey(
        WorkflowDefinition, on_delete=models.CASCADE, related_name="versions"
    )
    number = models.PositiveIntegerField()
    graph = models.JSONField()
    bpmn = models.TextField()
    process_key = models.CharField(max_length=64)
    process_definition_id = models.CharField(max_length=128)
    deployment_id = models.CharField(max_length=64)
    checksum = models.CharField(max_length=64)
    required_permissions = models.JSONField(default=list)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["definition", "number"], name="uq_workflow_version")
        ]

    def __str__(self) -> str:
        return f"{self.definition_id} v{self.number}"


class RunStatus(models.TextChoices):
    RUNNING = "running", "Running"
    SUSPENDED = "suspended", "Suspended"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class WorkflowRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(
        "tenancy.Organization", on_delete=models.CASCADE, related_name="workflow_runs"
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace", on_delete=models.CASCADE, related_name="workflow_runs"
    )
    version = models.ForeignKey(WorkflowVersion, on_delete=models.PROTECT, related_name="runs")
    process_instance_id = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=16, choices=RunStatus.choices, default=RunStatus.RUNNING)
    inputs = models.JSONField(default=dict)
    outputs = models.JSONField(default=dict)
    error = models.JSONField(null=True, blank=True)
    # DIST-001: the same key and inputs return the original run; different inputs are a conflict.
    idempotency_key = models.CharField(max_length=200)
    fingerprint = models.CharField(max_length=64)
    # The credential the run acts with (ADR-0036): the starter's session or API key, re-validated on every use.
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    session_id = models.UUIDField(null=True, blank=True)
    api_key_id = models.UUIDField(null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "idempotency_key"], name="uq_workflow_run_idempotency"
            ),
            models.CheckConstraint(
                condition=Q(session_id__isnull=True) | Q(api_key_id__isnull=True),
                name="ck_workflow_run_one_credential",
            ),
        ]
        indexes = [models.Index(fields=["organization", "workspace", "started_at"])]

    def __str__(self) -> str:
        return str(self.pk)


class FeatureFlag(models.Model):
    """A feature flag for an organization, optionally overridden per workspace (ADR-0039)."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(
        "tenancy.Organization", on_delete=models.CASCADE, related_name="feature_flags"
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace",
        on_delete=models.CASCADE,
        related_name="feature_flags",
        null=True,
        blank=True,
    )
    key = models.CharField(max_length=64)
    enabled = models.BooleanField(default=False)
    description = models.CharField(max_length=500, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "key"],
                condition=Q(workspace__isnull=True),
                name="uq_flag_organization",
            ),
            models.UniqueConstraint(
                fields=["organization", "workspace", "key"],
                condition=Q(workspace__isnull=False),
                name="uq_flag_workspace",
            ),
        ]

    def __str__(self) -> str:
        return self.key
