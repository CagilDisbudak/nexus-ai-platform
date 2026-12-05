"""Read-only audit event API (there are intentionally no mutating endpoints)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, ClassVar

from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from nexus_control.audit.models import AuditEvent, Outcome
from nexus_control.common.pagination import TimeOrderedCursorPagination
from nexus_control.iam.permissions import OrganizationScopedView


class AuditEventSerializer(serializers.ModelSerializer[AuditEvent]):
    actor = serializers.SerializerMethodField()
    resource = serializers.SerializerMethodField()

    class Meta:
        model = AuditEvent
        fields = [
            "id",
            "occurred_at",
            "action",
            "outcome",
            "actor",
            "resource",
            "workspace_id",
            "correlation_id",
            "execution_id",
            "approval_id",
            "ip_address",
            "user_agent",
            "metadata",
        ]
        read_only_fields = fields

    def get_actor(self, event: AuditEvent) -> dict[str, str]:
        return {"type": event.actor_type, "id": event.actor_id, "label": event.actor_label}

    def get_resource(self, event: AuditEvent) -> dict[str, str]:
        return {"type": event.resource_type, "id": event.resource_id}


def _parse_time(name: str, value: str) -> datetime:
    parsed = parse_datetime(value)
    if parsed is None or parsed.tzinfo is None:
        raise ValidationError({name: ["Use an ISO 8601 timestamp with a time zone."]})
    return parsed


class AuditEventListView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "audit:read"}

    @extend_schema(
        operation_id="audit_events_list",
        parameters=[
            OpenApiParameter(
                "action", OpenApiTypes.STR, description="Exact action or prefix ending in '.*'."
            ),
            OpenApiParameter("outcome", OpenApiTypes.STR, enum=[o.value for o in Outcome]),
            OpenApiParameter("actor_id", OpenApiTypes.STR),
            OpenApiParameter("resource_type", OpenApiTypes.STR),
            OpenApiParameter("resource_id", OpenApiTypes.STR),
            OpenApiParameter("workspace_id", OpenApiTypes.UUID),
            OpenApiParameter("occurred_after", OpenApiTypes.DATETIME),
            OpenApiParameter("occurred_before", OpenApiTypes.DATETIME),
            OpenApiParameter("cursor", OpenApiTypes.STR),
            OpenApiParameter("limit", OpenApiTypes.INT),
        ],
        responses=AuditEventSerializer(many=True),
        tags=["audit"],
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        queryset = AuditEvent.objects.filter(organization_id=self.get_access().organization.pk)
        params = request.query_params
        if action := params.get("action"):
            queryset = (
                queryset.filter(action__startswith=action[:-1])
                if action.endswith(".*")
                else queryset.filter(action=action)
            )
        if outcome := params.get("outcome"):
            if outcome not in Outcome.values:
                raise ValidationError({"outcome": [f"Must be one of {', '.join(Outcome.values)}."]})
            queryset = queryset.filter(outcome=outcome)
        for field in ("actor_id", "resource_type", "resource_id"):
            if value := params.get(field):
                queryset = queryset.filter(**{field: value[:64]})
        if workspace_id := params.get("workspace_id"):
            try:
                queryset = queryset.filter(workspace_id=uuid.UUID(workspace_id))
            except ValueError as exc:
                raise ValidationError({"workspace_id": ["Must be a valid UUID."]}) from exc
        if after := params.get("occurred_after"):
            queryset = queryset.filter(occurred_at__gte=_parse_time("occurred_after", after))
        if before := params.get("occurred_before"):
            queryset = queryset.filter(occurred_at__lt=_parse_time("occurred_before", before))

        paginator = TimeOrderedCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AuditEventSerializer(page, many=True).data)
