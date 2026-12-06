"""Request and response schemas for authentication and the current user."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from nexus_control.accounts.models import AuthSession, User
from nexus_control.iam.models import RoleAssignment

TRANSPORT_CHOICES = [("cookie", "cookie"), ("body", "body")]


class UserSerializer(serializers.ModelSerializer[User]):
    is_platform_admin = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "display_name", "created_at", "is_platform_admin"]
        read_only_fields = fields

    def get_is_platform_admin(self, user: User) -> bool:
        return RoleAssignment.objects.filter(
            user=user, scope_type=RoleAssignment.ScopeType.PLATFORM
        ).exists()


class UpdateUserSerializer(serializers.Serializer[Any]):
    display_name = serializers.CharField(min_length=1, max_length=150)


class RegisterSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, max_length=256, trim_whitespace=False)
    display_name = serializers.CharField(min_length=1, max_length=150)
    refresh_token_transport = serializers.ChoiceField(choices=TRANSPORT_CHOICES, default="cookie")
    invitation_token = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=128,
        write_only=True,
        help_text=(
            "Invitation link token. Required when registration is invite-only; when present, the new "
            "account joins the inviting organization (the email must match the invitation)."
        ),
    )


class LoginSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, max_length=256, trim_whitespace=False)
    refresh_token_transport = serializers.ChoiceField(choices=TRANSPORT_CHOICES, default="cookie")


class RefreshSerializer(serializers.Serializer[Any]):
    refresh_token = serializers.CharField(required=False, max_length=4096)


class LogoutSerializer(serializers.Serializer[Any]):
    refresh_token = serializers.CharField(required=False, max_length=4096)


class TokenResponseSerializer(serializers.Serializer[Any]):
    token_type = serializers.CharField(default="Bearer")
    access_token = serializers.CharField()
    expires_in = serializers.IntegerField(help_text="Access token lifetime in seconds.")
    access_token_expires_at = serializers.DateTimeField()
    refresh_token = serializers.CharField(
        required=False, help_text="Only present when refresh_token_transport is 'body'."
    )
    refresh_token_expires_at = serializers.DateTimeField()
    user = UserSerializer()


class ChangePasswordSerializer(serializers.Serializer[Any]):
    current_password = serializers.CharField(write_only=True, max_length=256, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, max_length=256, trim_whitespace=False)


class ChangePasswordResponseSerializer(serializers.Serializer[Any]):
    revoked_sessions = serializers.IntegerField()


class SessionSerializer(serializers.ModelSerializer[AuthSession]):
    is_current = serializers.SerializerMethodField()

    class Meta:
        model = AuthSession
        fields = [
            "id",
            "created_at",
            "last_refreshed_at",
            "expires_at",
            "ip_address",
            "user_agent",
            "is_current",
        ]
        read_only_fields = fields

    def get_is_current(self, session: AuthSession) -> bool:
        current = self.context.get("current_session_id")
        return current is not None and session.pk == current
