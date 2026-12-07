"""Internal approval APIs used by platform services (ADR-0027); never routed by the edge.

``POST /internal/v1/approvals`` and ``/consume`` act for the caller whose credential the service forwards, so
the requester is authenticated and authorized exactly like ``/internal/v1/authorize`` (delegations included).
Only services in ``NEXUS_APPROVAL_SERVICES`` may create and consume approvals; services in
``NEXUS_APPROVAL_READERS`` may read and cancel them.
"""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from nexus_control.approvals import selectors, services
from nexus_control.approvals.models import ApprovalRequest, RiskCategory
from nexus_control.approvals.serializers import (
    ApprovalRequestDetailSerializer,
    ApprovalRequestSerializer,
)
from nexus_control.audit.actors import Actor
from nexus_control.audit.models import Outcome
from nexus_control.audit.services import record_event
from nexus_control.config import get_settings
from nexus_control.internal.subjects import Subject, authenticate_subject
from nexus_control.internal.views import InternalView, require_service

MAX_EXPIRY_SECONDS = 7 * 24 * 3600


class ApprovalCreateSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    workspace_id = serializers.UUIDField()
    idempotency_key = serializers.CharField(min_length=1, max_length=255)
    action = serializers.DictField()
    action_hash = serializers.RegexField(r"^[0-9a-f]{64}$")
    tool = serializers.CharField(max_length=200)
    target_resource = serializers.CharField(max_length=500, allow_blank=True)
    arguments = serializers.DictField()
    expected_effects = serializers.CharField(max_length=2000, allow_blank=True)
    risk_category = serializers.ChoiceField(choices=RiskCategory.choices)
    evidence = serializers.CharField(max_length=4000, allow_blank=True, default="")
    execution_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    agent_key = serializers.CharField(
        max_length=64, required=False, allow_null=True, allow_blank=True, default=None
    )
    expires_in_seconds = serializers.IntegerField(
        min_value=60, max_value=MAX_EXPIRY_SECONDS, default=86400
    )


class ApprovalConsumeSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    action_hash = serializers.CharField(max_length=64)


class ApprovalServiceCancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=2000)


def _requester(subject: Subject) -> services.Requester:
    return services.Requester(
        principal=subject.principal, api_key=subject.api_key, actor=subject.actor()
    )


def _representation(approval: ApprovalRequest) -> dict[str, Any]:
    fresh = selectors.approvals().get(pk=approval.pk)
    return dict(ApprovalRequestSerializer(fresh).data)


def _approval(approval_id: Any) -> ApprovalRequest:
    approval = ApprovalRequest.objects.filter(pk=approval_id).first()
    if approval is None:
        raise NotFound()
    return approval


class ApprovalCreateView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        service = require_service(request, get_settings().approval_services)
        serializer = ApprovalCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        subject = authenticate_subject(data["token"])
        access = subject.workspace_access(data["workspace_id"])  # 404 outside the caller's reach
        if access.workspace is None:  # pragma: no cover - workspace access always has one
            raise NotFound()
        if not access.has(services.WRITE_PERMISSION):
            record_event(
                action="authorization.denied",
                actor=subject.actor(),
                outcome=Outcome.DENIED,
                organization_id=access.organization.pk,
                workspace_id=access.workspace.pk,
                metadata={"permission": services.WRITE_PERMISSION, "service": service.name},
            )
            raise PermissionDenied(f"Missing permission: {services.WRITE_PERMISSION}.")
        approval, created = services.request_approval(
            organization=access.organization,
            workspace=access.workspace,
            draft=services.ApprovalDraft(
                idempotency_key=data["idempotency_key"],
                action=data["action"],
                action_hash=data["action_hash"],
                tool=data["tool"],
                target_resource=data["target_resource"],
                arguments=data["arguments"],
                expected_effects=data["expected_effects"],
                risk_category=data["risk_category"],
                evidence=data["evidence"],
                execution_id=data["execution_id"],
                agent_key=data["agent_key"] or None,
                expires_in_seconds=data["expires_in_seconds"],
            ),
            requester=_requester(subject),
            service=service.name,
        )
        return Response(
            _representation(approval),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ApprovalDetailInternalView(InternalView):
    @extend_schema(exclude=True)
    def get(self, request: Request, approval_id: Any) -> Response:
        require_service(request, get_settings().approval_readers)
        approval = services.expire_if_due(_approval(approval_id))
        # With the decisions (and their comments), so workflow approvals can carry the reviewer's comment.
        fresh = selectors.approvals().get(pk=approval.pk)
        data = dict(ApprovalRequestDetailSerializer(fresh).data)
        data.pop("can_decide", None)  # a person's capability; meaningless for a service
        return Response(data)


class ApprovalConsumeView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request, approval_id: Any) -> Response:
        service = require_service(request, get_settings().approval_services)
        serializer = ApprovalConsumeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subject = authenticate_subject(serializer.validated_data["token"])
        approval = _approval(approval_id)
        try:
            permissions: frozenset[str] | None = subject.workspace_access(
                approval.workspace_id
            ).permissions
        except NotFound:
            permissions = None
        consumed = services.consume_approval(
            approval=approval,
            requester=_requester(subject),
            permissions=permissions,
            presented_hash=serializer.validated_data["action_hash"],
            service=service.name,
        )
        return Response(_representation(consumed))


class ApprovalCancelInternalView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request, approval_id: Any) -> Response:
        service = require_service(request, get_settings().approval_readers)
        serializer = ApprovalServiceCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cancelled = services.cancel_approval(
            approval=_approval(approval_id),
            actor=services.DecisionActor.for_service(service.name),
            audit_actor=Actor.for_service(service.name),
            reason=serializer.validated_data["reason"],
        )
        return Response(_representation(cancelled))
