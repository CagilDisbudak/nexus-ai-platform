"""Organization, workspace, member, role-assignment, and invitation endpoints."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control.accounts.authentication import current_user
from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.common.pagination import StandardLimitOffsetPagination
from nexus_control.iam.authorization import (
    accessible_workspaces,
    request_api_key,
    request_service_account,
    request_user_id,
    resolve_permissions,
)
from nexus_control.iam.models import RoleAssignment
from nexus_control.iam.permissions import (
    OrganizationScopedView,
    RequiresInteractiveSession,
    WorkspaceScopedView,
)
from nexus_control.iam.services import RoleGrant, create_role_assignment, delete_role_assignment
from nexus_control.tenancy import selectors, services
from nexus_control.tenancy.models import (
    Invitation,
    Organization,
    OrganizationMembership,
    Workspace,
)
from nexus_control.tenancy.serializers import (
    AddMemberSerializer,
    InvitationCreatedSerializer,
    InvitationCreateSerializer,
    InvitationPreviewSerializer,
    InvitationSerializer,
    MemberSerializer,
    OrganizationCreateSerializer,
    OrganizationDetailSerializer,
    OrganizationSerializer,
    OrganizationUpdateSerializer,
    RoleAssignmentCreateSerializer,
    RoleAssignmentSerializer,
    WorkspaceCreateSerializer,
    WorkspaceDetailSerializer,
    WorkspaceSerializer,
    WorkspaceUpdateSerializer,
)


def _paginate(view: APIView, request: Request, queryset: Any, serializer_class: Any) -> Response:
    paginator = StandardLimitOffsetPagination()
    page = paginator.paginate_queryset(queryset, request, view=view)
    return paginator.get_paginated_response(serializer_class(page, many=True).data)


def _workspace_in(organization: Organization, workspace_id: Any) -> Workspace | None:
    if workspace_id is None:
        return None
    workspace = Workspace.objects.filter(pk=workspace_id, organization=organization).first()
    if workspace is None:
        raise ValidationError(
            {"workspace_id": ["The workspace does not belong to this organization."]}
        )
    return workspace


class OrganizationListCreateView(APIView):
    def get_permissions(self) -> list[Any]:
        if self.request.method == "POST":
            return [IsAuthenticated(), RequiresInteractiveSession()]
        return [IsAuthenticated()]

    @extend_schema(
        operation_id="organizations_list",
        responses=OrganizationSerializer(many=True),
        tags=["organizations"],
    )
    def get(self, request: Request) -> Response:
        service_account = request_service_account(request)
        queryset = (
            selectors.organizations_for_service_account(service_account)
            if service_account is not None
            else selectors.organizations_for_user(current_user(request))
        )
        key = request_api_key(request)
        if key is not None:
            queryset = queryset.filter(pk=key.organization_id)
        return Response(OrganizationSerializer(queryset, many=True).data)

    @extend_schema(
        operation_id="organizations_create",
        request=OrganizationCreateSerializer,
        responses={201: OrganizationDetailSerializer},
        tags=["organizations"],
        description="Creates an organization with a default workspace; the caller becomes Organization Administrator.",
    )
    def post(self, request: Request) -> Response:
        serializer = OrganizationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organization = services.create_organization(
            actor=Actor.from_request(request),
            user=current_user(request),
            name=serializer.validated_data["name"],
            slug=serializer.validated_data.get("slug"),
        )
        detailed = selectors.organization_with_counts(organization, current_user(request))

        permissions = resolve_permissions(request, organization.pk) or frozenset()
        data = OrganizationDetailSerializer(detailed, context={"permissions": permissions}).data
        return Response(data, status=status.HTTP_201_CREATED)


class OrganizationDetailView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "organization:read",
        "PATCH": "organization:update",
    }

    def _render(self, request: Request) -> Response:
        access = self.get_access()
        principal = request_service_account(request) or current_user(request)
        detailed = selectors.organization_with_counts(access.organization, principal)
        return Response(
            OrganizationDetailSerializer(detailed, context={"permissions": access.permissions}).data
        )

    @extend_schema(
        operation_id="organizations_retrieve",
        responses=OrganizationDetailSerializer,
        tags=["organizations"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        return self._render(request)

    @extend_schema(
        operation_id="organizations_update",
        request=OrganizationUpdateSerializer,
        responses=OrganizationDetailSerializer,
        tags=["organizations"],
    )
    def patch(self, request: Request, organization_id: Any) -> Response:
        serializer = OrganizationUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.update_organization(
            actor=Actor.from_request(request),
            organization=self.get_access().organization,
            changes={"name": serializer.validated_data["name"].strip()},
        )
        return self._render(request)


class MemberListCreateView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "member:read",
        "POST": "member:manage",
    }

    @extend_schema(
        operation_id="members_list",
        parameters=[
            OpenApiParameter("search", OpenApiTypes.STR, description="Filter by email or name.")
        ],
        responses=MemberSerializer(many=True),
        tags=["members"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        search = request.query_params.get("search", "").strip()[:100] or None
        queryset = selectors.members_of(self.get_access().organization, search=search)
        return _paginate(self, request, queryset, MemberSerializer)

    @extend_schema(
        operation_id="members_add",
        request=AddMemberSerializer,
        responses={201: MemberSerializer},
        tags=["members"],
        description="Adds a registered user to the organization with one or more role assignments.",
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = AddMemberSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grants = [
            RoleGrant(
                role_key=item["role"],
                workspace=_workspace_in(organization, item.get("workspace_id")),
            )
            for item in serializer.validated_data["role_assignments"]
        ]
        membership = services.add_member(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            email=serializer.validated_data["email"],
            grants=grants,
        )
        refreshed = selectors.members_of(organization).get(pk=membership.pk)
        return Response(MemberSerializer(refreshed).data, status=status.HTTP_201_CREATED)


class MemberDetailView(OrganizationScopedView):
    # DELETE is authorized in the handler: members may remove themselves; others need member:manage.
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "member:read", "DELETE": None}

    def _membership(self, membership_id: Any) -> OrganizationMembership:
        membership = (
            selectors.members_of(self.get_access().organization).filter(pk=membership_id).first()
        )
        if membership is None:
            raise NotFound()
        return membership

    @extend_schema(operation_id="members_retrieve", responses=MemberSerializer, tags=["members"])
    def get(self, request: Request, organization_id: Any, membership_id: Any) -> Response:
        return Response(MemberSerializer(self._membership(membership_id)).data)

    @extend_schema(
        operation_id="members_remove",
        responses={204: OpenApiResponse(description="Member removed.")},
        tags=["members"],
    )
    def delete(self, request: Request, organization_id: Any, membership_id: Any) -> Response:
        membership = self._membership(membership_id)
        # Leaving an organization is a lifecycle operation: API keys never qualify for self-removal.
        is_self_removal = membership.user_id == request_user_id(request)
        if not is_self_removal or request_api_key(request) is not None:
            self.require("member:manage")
        services.remove_member(
            actor=Actor.from_request(request),
            organization=self.get_access().organization,
            membership=membership,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class RoleAssignmentListCreateView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "member:read",
        "POST": "member:manage",
    }

    @extend_schema(
        operation_id="role_assignments_list",
        parameters=[
            OpenApiParameter("user_id", OpenApiTypes.UUID),
            OpenApiParameter("workspace_id", OpenApiTypes.UUID),
        ],
        responses=RoleAssignmentSerializer(many=True),
        tags=["members"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        # People's assignments; service-account assignments are listed under the service account.
        queryset = (
            RoleAssignment.objects.filter(
                organization=self.get_access().organization, user__isnull=False
            )
            .select_related("role", "user", "workspace")
            .order_by("user__email", "scope_type", "role__key")
        )
        for parameter in ("user_id", "workspace_id"):
            value = request.query_params.get(parameter)
            if value:
                try:
                    queryset = queryset.filter(**{parameter: value})
                except Exception as exc:
                    raise ValidationError({parameter: ["Must be a valid UUID."]}) from exc
        return _paginate(self, request, queryset, RoleAssignmentSerializer)

    @extend_schema(
        operation_id="role_assignments_create",
        request=RoleAssignmentCreateSerializer,
        responses={201: RoleAssignmentSerializer},
        tags=["members"],
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = RoleAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(pk=serializer.validated_data["user_id"]).first()
        if user is None:
            raise ValidationError(
                {"user_id": ["The user is not an active member of this organization."]}
            )
        assignment = create_role_assignment(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            user=user,
            grant=RoleGrant(
                role_key=serializer.validated_data["role"],
                workspace=_workspace_in(
                    organization, serializer.validated_data.get("workspace_id")
                ),
            ),
        )
        return Response(RoleAssignmentSerializer(assignment).data, status=status.HTTP_201_CREATED)


class RoleAssignmentDetailView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {"DELETE": "member:manage"}

    @extend_schema(
        operation_id="role_assignments_delete",
        responses={204: OpenApiResponse(description="Role assignment removed.")},
        tags=["members"],
    )
    def delete(self, request: Request, organization_id: Any, assignment_id: Any) -> Response:
        organization = self.get_access().organization
        assignment = (
            RoleAssignment.objects.select_related("role", "workspace")
            .filter(pk=assignment_id, organization=organization, user__isnull=False)
            .first()
        )
        if assignment is None:
            raise NotFound()
        delete_role_assignment(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            assignment=assignment,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceListCreateView(OrganizationScopedView):
    # Listing is filtered to the workspaces the principal can read.
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": None,
        "POST": "workspace:create",
    }

    @extend_schema(
        operation_id="workspaces_list",
        responses=WorkspaceSerializer(many=True),
        tags=["workspaces"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        queryset = accessible_workspaces(request, self.get_access().organization).order_by(
            "-is_default", "name"
        )
        return Response(WorkspaceSerializer(queryset, many=True).data)

    @extend_schema(
        operation_id="workspaces_create",
        request=WorkspaceCreateSerializer,
        responses={201: WorkspaceSerializer},
        tags=["workspaces"],
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        serializer = WorkspaceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        workspace = services.create_workspace(
            actor=Actor.from_request(request),
            user=None if request_service_account(request) else current_user(request),
            organization=self.get_access().organization,
            name=data["name"],
            slug=data.get("slug"),
            description=data.get("description", ""),
            data_classification=data["data_classification"],
        )
        return Response(WorkspaceSerializer(workspace).data, status=status.HTTP_201_CREATED)


class WorkspaceDetailView(WorkspaceScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "workspace:read",
        "PATCH": "workspace:update",
    }

    def _render(self) -> Response:
        access = self.get_access()
        return Response(
            WorkspaceDetailSerializer(
                access.workspace, context={"permissions": access.permissions}
            ).data
        )

    @extend_schema(
        operation_id="workspaces_retrieve", responses=WorkspaceDetailSerializer, tags=["workspaces"]
    )
    def get(self, request: Request, workspace_id: Any) -> Response:
        return self._render()

    @extend_schema(
        operation_id="workspaces_update",
        request=WorkspaceUpdateSerializer,
        responses=WorkspaceDetailSerializer,
        tags=["workspaces"],
    )
    def patch(self, request: Request, workspace_id: Any) -> Response:
        serializer = WorkspaceUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        workspace = self.get_access().workspace
        if workspace is None:  # pragma: no cover - guaranteed by WorkspaceScopedView
            raise NotFound()
        changes = dict(serializer.validated_data)
        if "name" in changes:
            changes["name"] = changes["name"].strip()
        services.update_workspace(
            actor=Actor.from_request(request), workspace=workspace, changes=changes
        )
        return self._render()


# ---------------------------------------------------------------------------------------------
# Invitations (IAM-016)
# ---------------------------------------------------------------------------------------------


class InvitationListCreateView(OrganizationScopedView):
    pagination_class = StandardLimitOffsetPagination
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "member:manage",
        "POST": "member:manage",
    }

    @extend_schema(
        operation_id="invitations_list",
        description="Invitations of the organization, newest first (link tokens are never returned).",
        parameters=[
            OpenApiParameter(
                "status", OpenApiTypes.STR, enum=[choice.value for choice in Invitation.Status]
            )
        ],
        responses=InvitationSerializer(many=True),
        tags=["members"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        queryset = selectors.invitations_of(self.get_access().organization)
        wanted = request.query_params.get("status")
        if wanted:
            if wanted not in Invitation.Status.values:
                raise ValidationError(
                    {"status": [f"Must be one of {', '.join(Invitation.Status.values)}."]}
                )
            queryset = selectors.with_invitation_status(queryset, wanted)
        return _paginate(self, request, queryset, InvitationSerializer)

    @extend_schema(
        operation_id="invitations_create",
        request=InvitationCreateSerializer,
        responses={201: InvitationCreatedSerializer},
        tags=["members"],
        description=(
            "Creates an invitation link valid for 7 days. The response is the same whether or not the "
            "email belongs to a registered account or a member; the token is shown only once."
        ),
    )
    def post(self, request: Request, organization_id: Any) -> Response:
        organization = self.get_access().organization
        serializer = InvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grants = [
            RoleGrant(
                role_key=item["role"],
                workspace=_workspace_in(organization, item.get("workspace_id")),
            )
            for item in serializer.validated_data["role_assignments"]
        ]
        created = services.create_invitation(
            request=request,
            actor=Actor.from_request(request),
            organization=organization,
            inviter=current_user(request),
            email=serializer.validated_data["email"],
            grants=grants,
        )
        invitation = selectors.invitations_of(organization).get(pk=created.invitation.pk)
        response = Response(
            {
                "invitation": InvitationSerializer(invitation).data,
                "token": created.token,
                "accept_path": f"/invitations/{created.token}",
            },
            status=status.HTTP_201_CREATED,
        )
        response["Cache-Control"] = "no-store"
        return response


class InvitationRevokeView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": "member:manage"}

    @extend_schema(
        operation_id="invitations_revoke",
        request=None,
        responses=InvitationSerializer,
        tags=["members"],
        description="Revokes an invitation that was not accepted yet (idempotent).",
    )
    def post(self, request: Request, organization_id: Any, invitation_id: Any) -> Response:
        organization = self.get_access().organization
        invitation = selectors.invitations_of(organization).filter(pk=invitation_id).first()
        if invitation is None:
            raise NotFound()
        services.revoke_invitation(actor=Actor.from_request(request), invitation=invitation)
        refreshed = selectors.invitations_of(organization).get(pk=invitation.pk)
        return Response(InvitationSerializer(refreshed).data)


class InvitationPreviewView(APIView):
    """Public: what an invitation link is for, without revealing anything else."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="invitations_preview",
        description=(
            "Public: the organization name, masked email, expiry, and status of an invitation link. "
            "Nothing else is revealed."
        ),
        responses=InvitationPreviewSerializer,
        tags=["invitations"],
        auth=[],
    )
    def get(self, request: Request, token: str) -> Response:
        invitation = services.invitation_by_token(token)
        if invitation is None:
            raise NotFound()
        response = Response(InvitationPreviewSerializer(invitation).data)
        response["Cache-Control"] = "no-store"
        return response


class InvitationAcceptView(APIView):
    permission_classes = [IsAuthenticated, RequiresInteractiveSession]

    @extend_schema(
        operation_id="invitations_accept",
        request=None,
        responses=OrganizationSerializer,
        tags=["invitations"],
        description=(
            "Joins the organization with the invited roles. The signed-in account's email must match the "
            "invitation; an invitation can be used once."
        ),
    )
    def post(self, request: Request, token: str) -> Response:
        invitation = services.invitation_by_token(token)
        if invitation is None:
            raise NotFound()
        user = current_user(request)
        membership = services.accept_invitation(invitation_id=invitation.pk, user=user)
        organization = selectors.organizations_for_user(user).get(pk=membership.organization_id)
        return Response(OrganizationSerializer(organization).data)
