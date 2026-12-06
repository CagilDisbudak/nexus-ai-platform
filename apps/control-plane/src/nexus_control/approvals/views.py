"""Approval center endpoints (organization-scoped, ADR-0027).

Reading needs ``approval:read`` in the request's workspace. Decisions are human-only: API keys (including
service-account keys) are refused with ``403 human_decision_required``, and delegation tokens are never
accepted by public APIs. Deciding needs the request's ``required_permission`` (``approval:approve``) in its
workspace, and with separation of duties the requester cannot decide their own request.
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import Serializer

from nexus_control.accounts.authentication import current_user
from nexus_control.accounts.models import User
from nexus_control.approvals import selectors, services
from nexus_control.approvals.models import ApprovalRequest, ApprovalStatus, DecisionKind
from nexus_control.approvals.serializers import (
    ApprovalCancelSerializer,
    ApprovalCommentRequiredSerializer,
    ApprovalDecisionRequestSerializer,
    ApprovalRequestDetailSerializer,
    ApprovalRequestSerializer,
)
from nexus_control.audit.actors import Actor
from nexus_control.common.exceptions import HumanDecisionRequiredError
from nexus_control.common.pagination import StandardLimitOffsetPagination
from nexus_control.iam.authorization import (
    request_api_key,
    workspace_access,
    workspaces_with_permission,
)
from nexus_control.iam.permissions import OrganizationScopedView

READ_PERMISSION = "approval:read"


def _uuid_param(request: Request, name: str) -> uuid.UUID | None:
    value = request.query_params.get(name)
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ValidationError({name: ["Must be a valid UUID."]}) from exc


class ApprovalListView(OrganizationScopedView):
    # Filtered to the workspaces where the principal holds approval:read.
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": None}
    pagination_class = StandardLimitOffsetPagination

    @extend_schema(
        operation_id="approvals_list",
        description="Approval requests in the workspaces where you hold approval:read, newest first.",
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR, enum=ApprovalStatus.values),
            OpenApiParameter("workspace_id", OpenApiTypes.UUID),
            OpenApiParameter("execution_id", OpenApiTypes.UUID),
        ],
        responses=ApprovalRequestSerializer(many=True),
        tags=["approvals"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        organization = self.get_access().organization
        visible = workspaces_with_permission(request, organization, READ_PERMISSION)
        services.expire_due(organization_id=organization.pk, workspaces=visible)
        queryset = selectors.approvals().filter(organization=organization, workspace__in=visible)
        if wanted := request.query_params.get("status"):
            if wanted not in ApprovalStatus.values:
                raise ValidationError(
                    {"status": [f"Must be one of {', '.join(ApprovalStatus.values)}."]}
                )
            queryset = queryset.filter(status=wanted)
        if (workspace_id := _uuid_param(request, "workspace_id")) is not None:
            queryset = queryset.filter(workspace_id=workspace_id)
        if (execution_id := _uuid_param(request, "execution_id")) is not None:
            queryset = queryset.filter(execution_id=execution_id)
        paginator = StandardLimitOffsetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ApprovalRequestSerializer(page, many=True).data)


class _ApprovalView(OrganizationScopedView):
    def approval(self) -> ApprovalRequest:
        approval = (
            selectors.approvals()
            .filter(pk=self.kwargs["approval_id"], organization=self.get_access().organization)
            .first()
        )
        if approval is None:
            raise NotFound()
        return approval

    def workspace_permissions(self, approval: ApprovalRequest) -> frozenset[str]:
        """The principal's permissions in the request's workspace; 404 if it cannot address it."""
        access = workspace_access(self.request, self.get_access().organization, approval.workspace)
        if access is None:
            raise NotFound()
        return access.permissions

    def human(self) -> User:
        if request_api_key(self.request) is not None:
            raise HumanDecisionRequiredError()
        return current_user(self.request)

    def detail(self, approval: ApprovalRequest) -> Response:
        fresh = selectors.approvals().get(pk=approval.pk)
        permissions = self.workspace_permissions(fresh)
        user = None if request_api_key(self.request) is not None else current_user(self.request)
        context = {"can_decide": services.can_decide(fresh, user, permissions)}
        return Response(ApprovalRequestDetailSerializer(fresh, context=context).data)


class ApprovalDetailView(_ApprovalView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": None}

    @extend_schema(
        operation_id="approvals_retrieve",
        description="One approval request with its exact action, hash, and decision history.",
        responses=ApprovalRequestDetailSerializer,
        tags=["approvals"],
    )
    def get(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        approval = self.approval()
        if READ_PERMISSION not in self.workspace_permissions(approval):
            raise PermissionDenied(f"Missing permission: {READ_PERMISSION}.")
        return self.detail(services.expire_if_due(approval))


class _ApprovalDecisionView(_ApprovalView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": None}
    decision: ClassVar[DecisionKind]
    body: ClassVar[type[Serializer[Any]]]

    def post(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        approval = self.approval()
        permissions = self.workspace_permissions(approval)
        user = self.human()
        serializer = self.body(data=request.data)
        serializer.is_valid(raise_exception=True)
        decided = services.decide_approval(
            approval=approval,
            user=user,
            permissions=permissions,
            decision=self.decision,
            comment=serializer.validated_data["comment"],
        )
        return self.detail(decided)


_DECISION_RULES = (
    "Human-only (API keys and service accounts receive 403 human_decision_required); needs the request's "
    "required permission in its workspace; with separation of duties the requester cannot decide; the "
    "request must be pending and unexpired (409 otherwise)."
)


class ApprovalApproveView(_ApprovalDecisionView):
    decision = DecisionKind.APPROVE
    body = ApprovalDecisionRequestSerializer

    @extend_schema(
        operation_id="approvals_approve",
        description=f"Approves the exact action. {_DECISION_RULES}",
        request=ApprovalDecisionRequestSerializer,
        responses=ApprovalRequestDetailSerializer,
        tags=["approvals"],
    )
    def post(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        return super().post(request, organization_id, approval_id)


class ApprovalRejectView(_ApprovalDecisionView):
    decision = DecisionKind.REJECT
    body = ApprovalCommentRequiredSerializer

    @extend_schema(
        operation_id="approvals_reject",
        description=f"Rejects the action; a comment is required. {_DECISION_RULES}",
        request=ApprovalCommentRequiredSerializer,
        responses=ApprovalRequestDetailSerializer,
        tags=["approvals"],
    )
    def post(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        return super().post(request, organization_id, approval_id)


class ApprovalRequestChangesView(_ApprovalDecisionView):
    decision = DecisionKind.REQUEST_CHANGES
    body = ApprovalCommentRequiredSerializer

    @extend_schema(
        operation_id="approvals_request_changes",
        description=(
            f"Asks for a modified action (which needs a new approval); a comment is required. "
            f"{_DECISION_RULES}"
        ),
        request=ApprovalCommentRequiredSerializer,
        responses=ApprovalRequestDetailSerializer,
        tags=["approvals"],
    )
    def post(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        return super().post(request, organization_id, approval_id)


class ApprovalCancelView(_ApprovalView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": None}

    @extend_schema(
        operation_id="approvals_cancel",
        description=(
            "Cancels a pending request. Allowed for the person who requested it and for approvers "
            "(human-only)."
        ),
        request=ApprovalCancelSerializer,
        responses=ApprovalRequestDetailSerializer,
        tags=["approvals"],
    )
    def post(self, request: Request, organization_id: Any, approval_id: Any) -> Response:
        approval = self.approval()
        permissions = self.workspace_permissions(approval)
        user = self.human()
        services.ensure_can_cancel(approval, user, permissions)
        serializer = ApprovalCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cancelled = services.cancel_approval(
            approval=approval,
            actor=services.DecisionActor.for_principal(user),
            audit_actor=Actor.from_request(request),
            reason=serializer.validated_data["reason"],
            user=user,
        )
        return self.detail(cancelled)
