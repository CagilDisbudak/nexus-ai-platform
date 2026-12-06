"""Schemas for permissions, roles, API keys, and service accounts."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from nexus_control.iam.models import APIKey, Permission, Role, RoleAssignment, ServiceAccount
from nexus_control.tenancy.models import Organization
from nexus_control.tenancy.serializers import UserSummarySerializer, WorkspaceSummarySerializer


class PermissionSerializer(serializers.ModelSerializer[Permission]):
    class Meta:
        model = Permission
        fields = ["code", "scope_level", "category", "description", "grantable_to_api_keys"]
        read_only_fields = fields


class RoleSerializer(serializers.ModelSerializer[Role]):
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = ["id", "key", "name", "description", "scope_level", "is_system", "permissions"]
        read_only_fields = fields

    def get_permissions(self, role: Role) -> list[str]:
        return sorted(permission.code for permission in role.permissions.all())


class APIKeySerializer(serializers.ModelSerializer[APIKey]):
    owner = UserSummarySerializer()
    workspace_id = serializers.UUIDField(allow_null=True)
    status = serializers.ChoiceField(choices=["active", "expired", "revoked"])

    class Meta:
        model = APIKey
        fields = [
            "id",
            "name",
            "prefix",
            "scopes",
            "workspace_id",
            "owner",
            "status",
            "created_at",
            "expires_at",
            "last_used_at",
            "revoked_at",
        ]
        read_only_fields = fields


class APIKeyCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(min_length=1, max_length=120)
    scopes = serializers.ListField(
        child=serializers.CharField(max_length=64), allow_empty=False, max_length=50
    )
    workspace_id = serializers.UUIDField(required=False, allow_null=True)
    expires_in_days = serializers.IntegerField(required=False, min_value=1)


class APIKeyCreatedSerializer(serializers.Serializer[Any]):
    api_key = APIKeySerializer()
    token = serializers.CharField(
        help_text="The full API key. It is shown only once and cannot be retrieved later."
    )


class PlatformOrganizationSerializer(serializers.ModelSerializer[Organization]):
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Organization
        fields = ["id", "name", "slug", "status", "created_at", "member_count"]
        read_only_fields = fields


class ServiceAccountRoleAssignmentSerializer(serializers.ModelSerializer[RoleAssignment]):
    role = serializers.CharField(source="role.key")
    role_name = serializers.CharField(source="role.name")
    workspace = WorkspaceSummarySerializer(allow_null=True)

    class Meta:
        model = RoleAssignment
        fields = ["id", "role", "role_name", "scope_type", "workspace", "created_at"]
        read_only_fields = fields


class ServiceAccountSerializer(serializers.ModelSerializer[ServiceAccount]):
    organization_id = serializers.UUIDField(read_only=True)
    status = serializers.ChoiceField(choices=["active", "disabled"])
    created_by = UserSummarySerializer(allow_null=True)
    role_assignments = ServiceAccountRoleAssignmentSerializer(many=True)

    class Meta:
        model = ServiceAccount
        fields = [
            "id",
            "organization_id",
            "name",
            "description",
            "status",
            "created_by",
            "created_at",
            "disabled_at",
            "role_assignments",
        ]
        read_only_fields = fields


class ServiceAccountCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(min_length=1, max_length=120)
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=2000, default=""
    )


class ServiceAccountUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(required=False, min_length=1, max_length=120)
    description = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class ServiceAccountRoleAssignmentCreateSerializer(serializers.Serializer[Any]):
    role = serializers.CharField(max_length=64)
    workspace_id = serializers.UUIDField(required=False, allow_null=True)


class ServiceAccountAPIKeySerializer(serializers.ModelSerializer[APIKey]):
    workspace_id = serializers.UUIDField(allow_null=True)
    service_account_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=["active", "expired", "revoked"])

    class Meta:
        model = APIKey
        fields = [
            "id",
            "name",
            "prefix",
            "scopes",
            "workspace_id",
            "service_account_id",
            "status",
            "created_at",
            "expires_at",
            "last_used_at",
            "revoked_at",
        ]
        read_only_fields = fields


class ServiceAccountAPIKeyCreatedSerializer(serializers.Serializer[Any]):
    api_key = ServiceAccountAPIKeySerializer()
    token = serializers.CharField(
        help_text="The full API key. It is shown only once and cannot be retrieved later."
    )
