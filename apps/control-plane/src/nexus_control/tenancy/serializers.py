"""Schemas for organizations, workspaces, members, role assignments, and invitations."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from nexus_control.accounts.models import User
from nexus_control.iam.models import RoleAssignment
from nexus_control.tenancy.models import (
    Invitation,
    Organization,
    OrganizationMembership,
    Workspace,
    slug_validator,
)


class UserSummarySerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ["id", "email", "display_name"]
        read_only_fields = fields


class WorkspaceSummarySerializer(serializers.ModelSerializer[Workspace]):
    class Meta:
        model = Workspace
        fields = ["id", "name", "slug"]
        read_only_fields = fields


class RoleAssignmentSerializer(serializers.ModelSerializer[RoleAssignment]):
    role = serializers.CharField(source="role.key")
    role_name = serializers.CharField(source="role.name")
    user = UserSummarySerializer()
    workspace = WorkspaceSummarySerializer(allow_null=True)

    class Meta:
        model = RoleAssignment
        fields = ["id", "role", "role_name", "scope_type", "user", "workspace", "created_at"]
        read_only_fields = fields


class MyRoleSerializer(serializers.ModelSerializer[RoleAssignment]):
    role = serializers.CharField(source="role.key")
    role_name = serializers.CharField(source="role.name")

    class Meta:
        model = RoleAssignment
        fields = ["id", "role", "role_name", "scope_type", "workspace_id"]
        read_only_fields = fields


class OrganizationSerializer(serializers.ModelSerializer[Organization]):
    my_roles = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = ["id", "name", "slug", "status", "created_at", "updated_at", "my_roles"]
        read_only_fields = fields

    def get_my_roles(self, organization: Organization) -> list[dict[str, Any]]:
        assignments = getattr(organization, "my_assignments", [])
        return MyRoleSerializer(assignments, many=True).data  # type: ignore[return-value]


class OrganizationDetailSerializer(OrganizationSerializer):
    my_permissions = serializers.SerializerMethodField()
    member_count = serializers.IntegerField(read_only=True)
    workspace_count = serializers.IntegerField(read_only=True)

    class Meta(OrganizationSerializer.Meta):
        fields = [
            *OrganizationSerializer.Meta.fields,
            "my_permissions",
            "member_count",
            "workspace_count",
        ]
        read_only_fields = fields

    def get_my_permissions(self, organization: Organization) -> list[str]:
        return sorted(self.context.get("permissions", ()))


class OrganizationCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(min_length=2, max_length=120)
    slug = serializers.CharField(required=False, max_length=50, validators=[slug_validator])


class OrganizationUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(min_length=2, max_length=120)


class WorkspaceSerializer(serializers.ModelSerializer[Workspace]):
    organization_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Workspace
        fields = [
            "id",
            "organization_id",
            "name",
            "slug",
            "description",
            "data_classification",
            "is_default",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class WorkspaceDetailSerializer(WorkspaceSerializer):
    my_permissions = serializers.SerializerMethodField()

    class Meta(WorkspaceSerializer.Meta):
        fields = [*WorkspaceSerializer.Meta.fields, "my_permissions"]
        read_only_fields = fields

    def get_my_permissions(self, workspace: Workspace) -> list[str]:
        return sorted(self.context.get("permissions", ()))


class WorkspaceCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(min_length=2, max_length=120)
    slug = serializers.CharField(required=False, max_length=50, validators=[slug_validator])
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=2000, default=""
    )
    data_classification = serializers.ChoiceField(
        choices=Workspace.DataClassification.choices, default=Workspace.DataClassification.INTERNAL
    )


class WorkspaceUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(required=False, min_length=2, max_length=120)
    slug = serializers.CharField(required=False, max_length=50, validators=[slug_validator])
    description = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    data_classification = serializers.ChoiceField(
        required=False, choices=Workspace.DataClassification.choices
    )


class MemberSerializer(serializers.ModelSerializer[OrganizationMembership]):
    user = UserSummarySerializer()
    role_assignments = serializers.SerializerMethodField()
    joined_at = serializers.DateTimeField(source="created_at")

    class Meta:
        model = OrganizationMembership
        fields = ["id", "user", "status", "joined_at", "role_assignments"]
        read_only_fields = fields

    def get_role_assignments(self, membership: OrganizationMembership) -> list[dict[str, Any]]:
        assignments = getattr(membership.user, "organization_assignments", [])
        return [
            {
                "id": assignment.pk,
                "role": assignment.role.key,
                "role_name": assignment.role.name,
                "scope_type": assignment.scope_type,
                "workspace": WorkspaceSummarySerializer(assignment.workspace).data
                if assignment.workspace
                else None,
            }
            for assignment in assignments
        ]


MAX_ROLE_GRANTS = 20


class RoleGrantSerializer(serializers.Serializer[Any]):
    role = serializers.CharField(max_length=64)
    workspace_id = serializers.UUIDField(required=False, allow_null=True)


class AddMemberSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    role_assignments = RoleGrantSerializer(many=True, allow_empty=False)

    def validate_role_assignments(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(value) > MAX_ROLE_GRANTS:
            raise serializers.ValidationError(
                f"At most {MAX_ROLE_GRANTS} role assignments per request."
            )
        seen = {(item["role"], item.get("workspace_id")) for item in value}
        if len(seen) != len(value):
            raise serializers.ValidationError("Duplicate role assignments.")
        return value


class RoleAssignmentCreateSerializer(serializers.Serializer[Any]):
    user_id = serializers.UUIDField()
    role = serializers.CharField(max_length=64)
    workspace_id = serializers.UUIDField(required=False, allow_null=True)


class InvitationCreateSerializer(AddMemberSerializer):
    """Same payload and validation as adding a member directly."""


class InvitationRoleGrantSerializer(serializers.Serializer[Any]):
    role = serializers.CharField()
    workspace_id = serializers.UUIDField(allow_null=True)


class InvitationSerializer(serializers.ModelSerializer[Invitation]):
    role_assignments = InvitationRoleGrantSerializer(many=True)
    status = serializers.ChoiceField(choices=Invitation.Status.choices)
    created_by = UserSummarySerializer(allow_null=True)
    accepted_by = UserSummarySerializer(allow_null=True)

    class Meta:
        model = Invitation
        fields = [
            "id",
            "email",
            "role_assignments",
            "status",
            "created_by",
            "created_at",
            "expires_at",
            "accepted_at",
            "accepted_by",
            "revoked_at",
        ]
        read_only_fields = fields


class InvitationCreatedSerializer(serializers.Serializer[Any]):
    invitation = InvitationSerializer()
    token = serializers.CharField(
        help_text="The invitation link token. It is shown only once and cannot be retrieved later."
    )
    accept_path = serializers.CharField(help_text="Dashboard path of the invitation link.")


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


class InvitationPreviewSerializer(serializers.Serializer[Any]):
    """The only information an invitation link reveals without signing in."""

    organization_name = serializers.CharField()
    email_masked = serializers.CharField()
    expires_at = serializers.DateTimeField()
    status = serializers.ChoiceField(choices=Invitation.Status.choices)

    def to_representation(self, instance: Any) -> dict[str, Any]:
        invitation: Invitation = instance
        return {
            "organization_name": invitation.organization.name,
            "email_masked": mask_email(invitation.email),
            "expires_at": serializers.DateTimeField().to_representation(invitation.expires_at),
            "status": invitation.status,
        }
