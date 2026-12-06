"""Role catalog, API key, service account, and platform administration endpoints."""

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
from nexus_control.iam import selectors, services
from nexus_control.iam.authorization import (
    platform_permissions,
    request_api_key,
    request_user_id,
)
from nexus_control.iam.models import APIKey, Permission, Role, RoleAssignment, ServiceAccount
from nexus_control.iam.permissions import OrganizationScopedView
from nexus_control.iam.serializers import (
    APIKeyCreatedSerializer,
    APIKeyCreateSerializer,
    APIKeySerializer,
    PermissionSerializer,
    PlatformOrganizationSerializer,
    RoleSerializer,
    ServiceAccountAPIKeyCreatedSerializer,
    ServiceAccountAPIKeySerializer,
    ServiceAccountCreateSerializer,
    ServiceAccountRoleAssignmentCreateSerializer,
    ServiceAccountRoleAssignmentSerializer,
    ServiceAccountSerializer,
    ServiceAccountUpdateSerializer,
)
from nexus_control.iam.services import RoleGrant, create_api_key, revoke_api_key
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace


def _workspace_of(organization: Organization, workspace_id: Any) -> Workspace | None:
    if workspace_id is None:
        return None
    workspace = Workspace.objects.filter(pk=workspace_id, organization=organization).first()
    if workspace is None:
        raise ValidationError(
            {"workspace_id": ["The workspace does not belong to this organization."]}
        )
    return workspace


def _paginate(view: APIView, request: Request, queryset: Any, serializer_class: Any) -> Response:
    paginator = StandardLimitOffsetPagination()
    page = paginator.paginate_queryset(queryset, request, view=view)
    return paginator.get_paginated_response(serializer_class(page, many=True).data)


def _created_key_response(api_key_data: Any, token: str) -> Response:
    response = Response({"api_key": api_key_data, "token": token}, status=status.HTTP_201_CREATED)
    response["Cache-Control"] = "no-store"
    return response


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
        # Personal keys only: service-account keys are listed under their service account.
        queryset = APIKey.objects.filter(
            organization=access.organization, owner__isnull=False
        ).select_related("owner")
        if request.query_params.get("owner") == "me" or not access.has("api_key:read"):
            user_id = request_user_id(request)
            queryset = queryset.filter(owner_id=user_id) if user_id else queryset.none()
        queryset = queryset.order_by("-created_at")
        return _paginate(self, request, queryset, APIKeySerializer)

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
        created = create_api_key(
            actor=Actor.from_request(request),
            organization=organization,
            owner=current_user(request),
            name=data["name"],
            scopes=data["scopes"],
            workspace=_workspace_of(organization, data.get("workspace_id")),
            expires_in_days=data.get("expires_in_days"),
        )
        return _created_key_response(APIKeySerializer(created.api_key).data, created.token)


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
        api_key = APIKey.objects.filter(
            pk=key_id, organization=access.organization, owner__isnull=False
        ).first()
        if api_key is None:
            raise NotFound()
        if api_key.owner_id != request_user_id(request):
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


# ---------------------------------------------------------------------------------------------
# Service accounts (IAM-015)
# ---------------------------------------------------------------------------------------------


class _ServiceAccountView(OrganizationScopedView):
    def service_account(self) -> ServiceAccount:
        service_account = selectors.service_account_in(
            self.get_access().organization, self.kwargs["service_account_id"]
        )
        if service_account is None:
            raise NotFound()
        return service_account

    def render(self, service_account: ServiceAccount, status_code: int = 200) -> Response:
        refreshed = selectors.service_account_in(self.get_access().organization, service_account.pk)
        return Response(ServiceAccountSerializer(refreshed).data, status=status_code)


class ServiceAccountListCreateView(OrganizationScopedView):
    pagination_class = StandardLimitOffsetPagination
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "service_account:read",
        "POST": "service_account:manage",
    }

    @extend_schema(
        operation_id="service_accounts_list",
        description="Service accounts of the organization with their role assignments.",
        responses=ServiceAccountSerializer(many=True),
        tags=["service-accounts"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        queryset = selectors.service_accounts_of(self.get_access().organization)
        return _paginate(self, request, queryset, ServiceAccountSerializer)

    @extend_schema(
        operation_id="service_accounts_create",
        request=ServiceAccountCreateSerializer,
        responses={201: ServiceAccountSerializer},
        tags=["service-accounts"],
        description="Creates a non-human principal. It has no permissions until roles are assigned.",
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        serializer = ServiceAccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organization = self.get_access().organization
        service_account = services.create_service_account(
            actor=Actor.from_request(request),
            organization=organization,
            creator=current_user(request),
            name=serializer.validated_data["name"],
            description=serializer.validated_data["description"],
        )
        refreshed = selectors.service_account_in(organization, service_account.pk)
        return Response(ServiceAccountSerializer(refreshed).data, status=status.HTTP_201_CREATED)


class ServiceAccountDetailView(_ServiceAccountView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "service_account:read",
        "PATCH": "service_account:manage",
    }

    @extend_schema(
        operation_id="service_accounts_retrieve",
        description="One service account with its role assignments.",
        responses=ServiceAccountSerializer,
        tags=["service-accounts"],
    )
    def get(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        return Response(ServiceAccountSerializer(self.service_account()).data)

    @extend_schema(
        operation_id="service_accounts_update",
        description="Renames a service account or changes its description.",
        request=ServiceAccountUpdateSerializer,
        responses=ServiceAccountSerializer,
        tags=["service-accounts"],
    )
    def patch(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        serializer = ServiceAccountUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        service_account = services.update_service_account(
            actor=Actor.from_request(request),
            service_account=self.service_account(),
            changes=dict(serializer.validated_data),
        )
        return self.render(service_account)


class ServiceAccountDisableView(_ServiceAccountView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": "service_account:manage"}
    disabled = True

    @extend_schema(
        operation_id="service_accounts_disable",
        request=None,
        responses=ServiceAccountSerializer,
        tags=["service-accounts"],
        description="Disables the service account; its API keys stop authenticating immediately.",
    )
    def post(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        service_account = services.set_service_account_disabled(
            actor=Actor.from_request(request),
            service_account=self.service_account(),
            disabled=self.disabled,
        )
        return self.render(service_account)


class ServiceAccountEnableView(ServiceAccountDisableView):
    disabled = False

    @extend_schema(
        operation_id="service_accounts_enable",
        request=None,
        responses=ServiceAccountSerializer,
        tags=["service-accounts"],
        description="Re-enables a disabled service account.",
    )
    def post(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        return super().post(request, organization_id, service_account_id)


class ServiceAccountRoleAssignmentListCreateView(_ServiceAccountView):
    pagination_class = StandardLimitOffsetPagination
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "service_account:read",
        "POST": "service_account:manage",
    }

    @extend_schema(
        operation_id="service_account_role_assignments_list",
        description="Role assignments held by the service account.",
        responses=ServiceAccountRoleAssignmentSerializer(many=True),
        tags=["service-accounts"],
    )
    def get(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        queryset = selectors.service_account_assignments(self.service_account())
        return _paginate(self, request, queryset, ServiceAccountRoleAssignmentSerializer)

    @extend_schema(
        operation_id="service_account_role_assignments_create",
        request=ServiceAccountRoleAssignmentCreateSerializer,
        responses={201: ServiceAccountRoleAssignmentSerializer},
        tags=["service-accounts"],
        description="You can only grant roles whose permissions you hold at that scope.",
    )
    def post(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = ServiceAccountRoleAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = services.create_service_account_role_assignment(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            service_account=self.service_account(),
            grant=RoleGrant(
                role_key=serializer.validated_data["role"],
                workspace=_workspace_of(
                    organization, serializer.validated_data.get("workspace_id")
                ),
            ),
        )
        return Response(
            ServiceAccountRoleAssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


class ServiceAccountRoleAssignmentDetailView(_ServiceAccountView):
    required_permissions: ClassVar[dict[str, str | None]] = {"DELETE": "service_account:manage"}

    @extend_schema(
        operation_id="service_account_role_assignments_delete",
        description="Removes a role assignment (you must hold the role's permissions at that scope).",
        responses={204: OpenApiResponse(description="Role assignment removed.")},
        tags=["service-accounts"],
    )
    def delete(
        self, request: Request, organization_id: Any, service_account_id: Any, assignment_id: Any
    ) -> Response:
        assignment: RoleAssignment | None = (
            selectors.service_account_assignments(self.service_account())
            .filter(pk=assignment_id)
            .first()
        )
        if assignment is None:
            raise NotFound()
        services.delete_service_account_role_assignment(
            request=request,
            actor=Actor.from_request(request),
            organization=self.get_access().organization,
            assignment=assignment,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class ServiceAccountAPIKeyListCreateView(_ServiceAccountView):
    pagination_class = StandardLimitOffsetPagination
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "service_account:read",
        "POST": "service_account:manage",
    }

    @extend_schema(
        operation_id="service_account_api_keys_list",
        description="API key metadata of the service account (secrets are never returned).",
        responses=ServiceAccountAPIKeySerializer(many=True),
        tags=["service-accounts"],
    )
    def get(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        queryset = selectors.service_account_keys(self.service_account())
        return _paginate(self, request, queryset, ServiceAccountAPIKeySerializer)

    @extend_schema(
        operation_id="service_account_api_keys_create",
        request=APIKeyCreateSerializer,
        responses={201: ServiceAccountAPIKeyCreatedSerializer},
        tags=["service-accounts"],
        description=(
            "Creates an API key that authenticates as the service account. Scopes must be held by the "
            "service account and by you."
        ),
    )
    def post(self, request: Request, organization_id: Any, service_account_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = APIKeyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        created = services.create_service_account_api_key(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            service_account=self.service_account(),
            name=data["name"],
            scopes=data["scopes"],
            workspace=_workspace_of(organization, data.get("workspace_id")),
            expires_in_days=data.get("expires_in_days"),
        )
        return _created_key_response(
            ServiceAccountAPIKeySerializer(created.api_key).data, created.token
        )


class ServiceAccountAPIKeyDetailView(_ServiceAccountView):
    required_permissions: ClassVar[dict[str, str | None]] = {"DELETE": "service_account:manage"}

    @extend_schema(
        operation_id="service_account_api_keys_revoke",
        description="Revokes one of the service account's API keys.",
        responses={204: OpenApiResponse(description="API key revoked (idempotent).")},
        tags=["service-accounts"],
    )
    def delete(
        self, request: Request, organization_id: Any, service_account_id: Any, key_id: Any
    ) -> Response:
        api_key = selectors.service_account_keys(self.service_account()).filter(pk=key_id).first()
        if api_key is None:
            raise NotFound()
        revoke_api_key(actor=Actor.from_request(request), api_key=api_key)
        return Response(status=status.HTTP_204_NO_CONTENT)
