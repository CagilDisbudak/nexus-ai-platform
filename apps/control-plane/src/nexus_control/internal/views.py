"""Service-to-service APIs: authorization decisions, delegations, and audit event ingestion (ADR-0014).

Other services forward the caller's credential (access token, API key, or delegation token) instead of
validating it themselves, so sessions, key revocation, role assignments, and tenant isolation are evaluated in
exactly one place.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotAuthenticated, NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control.accounts import delegation
from nexus_control.accounts.authentication import SessionAuth
from nexus_control.audit.actors import Actor
from nexus_control.audit.models import ActorType, AuditEvent, Outcome
from nexus_control.audit.services import record_event
from nexus_control.common.context import RequestContext
from nexus_control.common.exceptions import ProblemError
from nexus_control.config import get_settings
from nexus_control.iam.authorization import AccessContext
from nexus_control.iam.catalog import PERMISSIONS_BY_CODE
from nexus_control.iam.models import ServiceAccount
from nexus_control.internal.authentication import (
    IsInternalService,
    ServicePrincipal,
    ServiceTokenAuthentication,
)
from nexus_control.internal.subjects import Subject, authenticate_subject

_ACTION_PATTERN = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")
MAX_AUDIT_BATCH = 100


class DelegationRefusedError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "The delegation was refused."
    default_code = "delegation_refused"
    title = "Permission denied"


class ServiceNotAllowedError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This service may not use this API."
    default_code = "service_not_allowed"
    title = "Permission denied"


def current_service(request: Request) -> ServicePrincipal:
    principal: object = request.user
    if not isinstance(
        principal, ServicePrincipal
    ):  # pragma: no cover - guarded by IsInternalService
        raise NotAuthenticated()
    return principal


def require_service(request: Request, allowed: list[str]) -> ServicePrincipal:
    """The calling service, which must be one of ``allowed`` (configured per API)."""
    service = current_service(request)
    if service.name not in allowed:
        raise ServiceNotAllowedError()
    return service


class InternalView(APIView):
    authentication_classes = [ServiceTokenAuthentication]
    permission_classes = [IsInternalService]
    throttle_classes: list[Any] = []


class AuthorizeRequestSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    workspace_id = serializers.UUIDField(required=False, allow_null=True)


def _principal(subject: Subject) -> dict[str, Any]:
    """The principal block of an authorization decision.

    ``type`` is the credential type (``user`` session or ``api_key``); ``principal_type`` is who acts
    (``user`` or ``service_account``). For service accounts ``user_id`` is the service account's ID and
    ``email`` is null.
    """
    principal = subject.principal
    key = subject.api_key
    email, display_name = (
        (None, principal.name)
        if isinstance(principal, ServiceAccount)
        else (principal.email, principal.display_name)
    )
    return {
        "type": "api_key" if key is not None else "user",
        "principal_type": subject.principal_type,
        "user_id": str(principal.pk),
        "email": email,
        "display_name": display_name,
        "label": subject.label,
        "api_key_id": str(key.pk) if key is not None else None,
        "api_key_prefix": key.prefix if key is not None else None,
        "session_id": str(subject.auth.session.pk)
        if isinstance(subject.auth, SessionAuth)
        else None,
    }


class AuthorizeView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        serializer = AuthorizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        subject = authenticate_subject(data["token"])
        claims = subject.claims
        workspace_id = data.get("workspace_id")
        organization_id = data.get("organization_id")
        if claims is not None:
            # A delegation is bound to one organization and workspace; anything else does not exist for it.
            if (workspace_id and workspace_id != claims.workspace_id) or (
                organization_id and organization_id != claims.organization_id
            ):
                raise NotFound()
            if not workspace_id and not organization_id:
                workspace_id = claims.workspace_id

        access: AccessContext | None = None
        if workspace_id:
            access = subject.workspace_access(workspace_id)
            if organization_id and access.organization.pk != organization_id:
                raise NotFound()
        elif organization_id:
            access = subject.organization_access(organization_id)

        principal = _principal(subject)
        if claims is not None:
            principal["delegation"] = {
                "id": str(claims.token_id),
                "service": claims.service,
                "reference": claims.reference,
                "expires_at": claims.expires_at.isoformat(),
            }
        body: dict[str, Any] = {
            "principal": principal,
            "organization": None,
            "workspace": None,
            "permissions": sorted(access.permissions) if access else [],
        }
        if access is not None:
            body["organization"] = {
                "id": str(access.organization.pk),
                "slug": access.organization.slug,
            }
            if access.workspace is not None:
                body["workspace"] = {
                    "id": str(access.workspace.pk),
                    "slug": access.workspace.slug,
                    "data_classification": access.workspace.data_classification,
                }
        return Response(body)


class DelegationRequestSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    workspace_id = serializers.UUIDField()
    scopes = serializers.ListField(
        child=serializers.CharField(max_length=64), min_length=1, max_length=50
    )
    ttl_seconds = serializers.IntegerField(min_value=60, max_value=86400)
    reference = serializers.CharField(max_length=128, allow_blank=True, default="")


class DelegationView(InternalView):
    """Exchange a caller's credential for a scoped, short-lived delegation token (ADR-0022)."""

    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        service = current_service(request)
        if service.name not in get_settings().delegation_services:
            raise DelegationRefusedError(
                "This service may not request delegations.", code="delegation_not_allowed"
            )
        serializer = DelegationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        subject = authenticate_subject(data["token"])
        if subject.claims is not None:
            raise DelegationRefusedError(
                "A delegation cannot be delegated again.", code="redelegation_not_allowed"
            )
        access = subject.workspace_access(data["workspace_id"])
        requested = frozenset(data["scopes"])
        unknown = sorted(code for code in requested if code not in PERMISSIONS_BY_CODE)
        missing = sorted(requested - set(access.permissions) - set(unknown))
        if unknown or missing:
            raise DelegationRefusedError(
                "The caller does not hold every requested permission in this workspace "
                f"(missing: {', '.join(missing) or 'none'}; unknown: {', '.join(unknown) or 'none'}).",
                code="scope_not_held",
            )
        issued = delegation.issue(
            user=subject.principal,
            auth=subject.auth,
            organization_id=access.organization.pk,
            workspace_id=data["workspace_id"],
            scopes=requested,
            service=service.name,
            reference=data["reference"],
            ttl_seconds=data["ttl_seconds"],
        )
        record_event(
            action="delegation.issued",
            actor=subject.actor(),
            organization_id=access.organization.pk,
            workspace_id=data["workspace_id"],
            resource_type="delegation",
            resource_id=issued.claims.token_id,
            metadata={
                "service": service.name,
                "scopes": sorted(requested),
                "reference": data["reference"],
                "expires_at": issued.claims.expires_at.isoformat(),
            },
        )
        return Response(
            {
                "token": issued.token,
                "delegation_id": str(issued.claims.token_id),
                "expires_at": issued.claims.expires_at.isoformat(),
                "scopes": sorted(requested),
            },
            status=status.HTTP_201_CREATED,
        )


class ActorSerializer(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=ActorType.choices)
    id = serializers.CharField(max_length=64, allow_blank=True, default="")
    # DRF's metaclass collects this field; the stubs confuse it with Field.label.
    label = serializers.CharField(max_length=320, allow_blank=True, default="")  # type: ignore[assignment]


class ExternalAuditEventSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    occurred_at = serializers.DateTimeField()
    organization_id = serializers.UUIDField(allow_null=True, required=False)
    workspace_id = serializers.UUIDField(allow_null=True, required=False)
    actor = ActorSerializer()
    action = serializers.CharField(max_length=128)
    resource_type = serializers.CharField(max_length=64, allow_blank=True, default="")
    resource_id = serializers.CharField(max_length=64, allow_blank=True, default="")
    outcome = serializers.ChoiceField(choices=Outcome.choices)
    correlation_id = serializers.CharField(max_length=128, allow_blank=True, default="")
    execution_id = serializers.UUIDField(allow_null=True, required=False)
    ip_address = serializers.IPAddressField(allow_null=True, required=False)
    user_agent = serializers.CharField(max_length=512, allow_blank=True, default="")
    metadata = serializers.DictField(required=False, default=dict)

    def validate_action(self, value: str) -> str:
        if not _ACTION_PATTERN.match(value):
            raise serializers.ValidationError("Use dotted lowercase actions such as model.created.")
        return value


class AuditBatchSerializer(serializers.Serializer[Any]):
    events = ExternalAuditEventSerializer(many=True, allow_empty=False)

    def validate_events(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(value) > MAX_AUDIT_BATCH:
            raise serializers.ValidationError(f"At most {MAX_AUDIT_BATCH} events per batch.")
        return value


class AuditIngestView(InternalView):
    """Idempotent ingestion: events are deduplicated by their ID (outbox redelivery is expected)."""

    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        serializer = AuditBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        service = current_service(request).name
        accepted = duplicates = 0
        for event in serializer.validated_data["events"]:
            event_id: uuid.UUID = event["id"]
            if AuditEvent.objects.filter(pk=event_id).exists():
                duplicates += 1
                continue
            actor = event["actor"]
            try:
                with transaction.atomic():
                    record_event(
                        event_id=event_id,
                        occurred_at=event["occurred_at"],
                        action=event["action"],
                        actor=Actor(
                            type=ActorType(actor["type"]), id=actor["id"], label=actor["label"]
                        ),
                        outcome=Outcome(event["outcome"]),
                        organization_id=event.get("organization_id"),
                        workspace_id=event.get("workspace_id"),
                        resource_type=event["resource_type"],
                        resource_id=event["resource_id"],
                        execution_id=event.get("execution_id"),
                        metadata={**event["metadata"], "source": service},
                        context=RequestContext(
                            correlation_id=event["correlation_id"] or "unknown",
                            client_ip=event.get("ip_address"),
                            user_agent=event["user_agent"] or None,
                        ),
                    )
            except IntegrityError:
                duplicates += 1  # a concurrent redelivery inserted the same event first
                continue
            accepted += 1
        return Response({"accepted": accepted, "duplicates": duplicates})
