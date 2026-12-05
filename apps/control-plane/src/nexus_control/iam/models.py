"""Permissions, roles, scoped role assignments, and API keys."""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils import timezone

from nexus_control.common.ids import uuid7
from nexus_control.common.models import UUIDModel
from nexus_control.iam.catalog import ScopeLevel


class Permission(models.Model):
    code = models.CharField(max_length=64, primary_key=True)
    scope_level = models.CharField(max_length=16, choices=[(s.value, s.value) for s in ScopeLevel])
    category = models.CharField(max_length=32)
    description = models.CharField(max_length=255)
    grantable_to_api_keys = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class Role(UUIDModel):
    organization = models.ForeignKey(
        "tenancy.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="custom_roles",
        help_text="Null for system roles; set for organization-defined custom roles.",
    )
    key = models.CharField(max_length=64)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True, default="")
    scope_level = models.CharField(
        max_length=16,
        choices=[
            (ScopeLevel.PLATFORM.value, "platform"),
            (ScopeLevel.ORGANIZATION.value, "organization"),
        ],
    )
    is_system = models.BooleanField(default=False)
    permissions = models.ManyToManyField(Permission, related_name="roles", blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "key"], name="iam_role_unique_key", nulls_distinct=False
            ),
        ]

    def __str__(self) -> str:
        return self.key


class RoleAssignment(UUIDModel):
    class ScopeType(models.TextChoices):
        PLATFORM = "platform", "Platform"
        ORGANIZATION = "organization", "Organization"
        WORKSPACE = "workspace", "Workspace"

    scope_type = models.CharField(max_length=16, choices=ScopeType.choices)
    organization = models.ForeignKey(
        "tenancy.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="assignments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="role_assignments"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        scope_type="platform", organization__isnull=True, workspace__isnull=True
                    )
                    | models.Q(
                        scope_type="organization",
                        organization__isnull=False,
                        workspace__isnull=True,
                    )
                    | models.Q(
                        scope_type="workspace", organization__isnull=False, workspace__isnull=False
                    )
                ),
                name="iam_roleassignment_scope_consistent",
            ),
            models.UniqueConstraint(
                fields=["role", "user", "organization", "workspace"],
                name="iam_roleassignment_unique",
                nulls_distinct=False,
            ),
        ]
        indexes = [
            models.Index(fields=["user", "organization"], name="iam_assignment_user_org"),
            models.Index(fields=["organization", "workspace"], name="iam_assignment_scope"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.role_id}@{self.scope_type}"


class APIKey(models.Model):
    """A personal API key. The secret is stored only as a keyed hash."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(
        "tenancy.Organization", on_delete=models.CASCADE, related_name="api_keys"
    )
    workspace = models.ForeignKey(
        "tenancy.Workspace",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="api_keys",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_keys"
    )
    name = models.CharField(max_length=120)
    prefix = models.CharField(max_length=16, unique=True)
    secret_hash = models.CharField(max_length=64)
    scopes = ArrayField(models.CharField(max_length=64), default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    is_api_key = True

    class Meta:
        indexes = [models.Index(fields=["organization", "owner"], name="iam_apikey_org_owner")]

    def __str__(self) -> str:
        return self.prefix

    @property
    def status(self) -> str:
        if self.revoked_at is not None:
            return "revoked"
        if self.expires_at is not None and self.expires_at <= timezone.now():
            return "expired"
        return "active"

    @property
    def is_usable(self) -> bool:
        return self.status == "active"
