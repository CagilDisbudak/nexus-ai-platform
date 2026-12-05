"""Role catalog, API key, and platform administration endpoints."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Count, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control.accounts.authentication import current_user
from nexus_control.audit.actors import Actor
from nexus_control.common.pagination import StandardLimitOffsetPagination
from nexus_control.iam.authorization import platform_permissions, request_api_key
from nexus_control.iam.models import APIKey, Permission, Role
from nexus_control.iam.permissions import OrganizationScopedView
from nexus_control.iam.serializers import (
    APIKeyCreatedSerializer,
    APIKeyCreateSerializer,
    APIKeySerializer,
    PermissionSerializer,
    PlatformOrganizationSerializer,
    RoleSerializer,
)
from nexus_control.iam.services import create_api_key, revoke_api_key
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace


class PermissionListView(APIView):
    @extend_schema(
        operation_id="permissions_list", responses=PermissionSerializer(many=True), tags=["roles"]
    )
    def get(self, request: Request) -> Response:
        return Response(PermissionSerializer(Permission.objects.all(), many=True).data)


class RoleListView(APIView):
    @extend_schema(
        operation_id="roles_list",
        responses=RoleSerializer(many=True),
        tags=["roles"],
        description="System roles available for assignment.",
    )
    def get(self, request: Request) -> Response:
        roles = (
            Role.objects.filter(organization__isnull=True)
            .prefetch_related("permissions")
            .order_by("name")
        )
        return Response(RoleSerializer(roles, many=True).data)


class APIKeyListCreateView(OrganizationScopedView):
    # Everyone sees their own keys; api_key:read reveals all keys of the organization.
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": None, "POST": "api_key:create"}

    @extend_schema(
        operation_id="api_keys_list",
        parameters=[
            OpenApiParameter(
                "owner",
                OpenApiTypes.STR,
                enum=["me", "all"],
                description="Defaults to 'all' when permitted.",
            )
        ],
        responses=APIKeySerializer(many=True),
        tags=["api-keys"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        access = self.get_access()
        queryset = APIKey.objects.filter(organization=access.organization).select_related("owner")
        if request.query_params.get("owner") == "me" or not access.has("api_key:read"):
            queryset = queryset.filter(owner=current_user(request))
        queryset = queryset.order_by("-created_at")
        paginator = StandardLimitOffsetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(APIKeySerializer(page, many=True).data)

    @extend_schema(
        operation_id="api_keys_create",
        request=APIKeyCreateSerializer,
        responses={201: APIKeyCreatedSerializer},
        tags=["api-keys"],
        description="Creates a personal API key whose scopes must be a subset of the caller's permissions.",
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = APIKeyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        workspace = None
        if data.get("workspace_id") is not None:
            workspace = Workspace.objects.filter(
                pk=data["workspace_id"], organization=organization
            ).first()
            if workspace is None:
                raise ValidationError(
                    {"workspace_id": ["The workspace does not belong to this organization."]}
                )
        created = create_api_key(
            actor=Actor.from_request(request),
            organization=organization,
            owner=current_user(request),
            name=data["name"],
            scopes=data["scopes"],
            workspace=workspace,
            expires_in_days=data.get("expires_in_days"),
        )
        response = Response(
            {"api_key": APIKeySerializer(created.api_key).data, "token": created.token},
            status=status.HTTP_201_CREATED,
        )
        response["Cache-Control"] = "no-store"
        return response


class APIKeyDetailView(OrganizationScopedView):
    # Owners may revoke their own keys; revoking others' keys requires api_key:manage.
    required_permissions: ClassVar[dict[str, str | None]] = {"DELETE": None}

    @extend_schema(
        operation_id="api_keys_revoke",
        responses={204: OpenApiResponse(description="API key revoked (idempotent).")},
        tags=["api-keys"],
    )
    def delete(self, request: Request, organization_id: Any, key_id: Any) -> Response:
        access = self.get_access()
        api_key = APIKey.objects.filter(pk=key_id, organization=access.organization).first()
        if api_key is None:
            raise NotFound()
        if api_key.owner_id != current_user(request).pk:
            if not access.has("api_key:read"):
                raise NotFound()
            self.require("api_key:manage")
        revoke_api_key(actor=Actor.from_request(request), api_key=api_key)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PlatformOrganizationListView(APIView):
    @extend_schema(
        operation_id="platform_organizations_list",
        responses=PlatformOrganizationSerializer(many=True),
        tags=["platform"],
        description="Organization metadata across the installation (platform administrators only).",
    )
    def get(self, request: Request) -> Response:
        is_key = request_api_key(request) is not None
        if is_key or "platform:read" not in platform_permissions(current_user(request).pk):
            raise PermissionDenied("Missing permission: platform:read.")
        queryset = Organization.objects.annotate(
            member_count=Count(
                "memberships", filter=Q(memberships__status=OrganizationMembership.Status.ACTIVE)
            )
        ).order_by("name")
        paginator = StandardLimitOffsetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            PlatformOrganizationSerializer(page, many=True).data
        )
