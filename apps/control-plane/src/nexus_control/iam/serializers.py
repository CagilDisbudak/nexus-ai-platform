"""Schemas for permissions, roles, and API keys."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from nexus_control.iam.models import APIKey, Permission, Role
from nexus_control.tenancy.models import Organization
from nexus_control.tenancy.serializers import UserSummarySerializer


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
