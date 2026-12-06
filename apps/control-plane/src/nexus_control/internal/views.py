"""Service-to-service APIs: authorization decisions and audit event ingestion (ADR-0014).

Other services forward the caller's credential (access token or API key) instead of validating it
themselves, so sessions, key revocation, role assignments, and tenant isolation are evaluated in exactly one
place.
"""

from __future__ import annotations

import re
import uuid
from types import SimpleNamespace
from typing import Any

from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control.accounts import delegation
from nexus_control.accounts.authentication import SessionAuth, authenticate_access_token
from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.audit.models import ActorType, AuditEvent, Outcome
from nexus_control.audit.services import record_event
from nexus_control.common.context import RequestContext
from nexus_control.common.exceptions import ProblemError
from nexus_control.config import get_settings
from nexus_control.iam.api_keys import KEY_PREFIX
from nexus_control.iam.authentication import authenticate_api_key
from nexus_control.iam.authorization import (
    AccessContext,
    resolve_organization_access,
    resolve_workspace_access,
)
from nexus_control.iam.catalog import PERMISSIONS_BY_CODE
from nexus_control.iam.models import APIKey
from nexus_control.internal.authentication import (
    IsInternalService,
    ServicePrincipal,
    ServiceTokenAuthentication,
)

_ACTION_PATTERN = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")
MAX_AUDIT_BATCH = 100


class SubjectAuthenticationError(ProblemError):
    """The forwarded credential is invalid; mirrors the subject's authentication error code."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "The forwarded credential is not valid."
    default_code = "authentication_failed"
    title = "Authentication required"


class DelegationRefusedError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "The delegation was refused."
    default_code = "delegation_refused"
    title = "Permission denied"


def current_service(request: Request) -> ServicePrincipal:
    principal: object = request.user
    if not isinstance(
        principal, ServicePrincipal
    ):  # pragma: no cover - guarded by IsInternalService
        raise NotAuthenticated()
    return principal


class InternalView(APIView):
    authentication_classes = [ServiceTokenAuthentication]
    permission_classes = [IsInternalService]
    throttle_classes: list[Any] = []


class AuthorizeRequestSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    organization_id = serializers.UUIDField(required=False, allow_null=True)
    workspace_id = serializers.UUIDField(required=False, allow_null=True)


def _subject_error(exc: AuthenticationFailed) -> SubjectAuthenticationError:
    codes = exc.get_codes()
    return SubjectAuthenticationError(
        str(exc.detail), code=codes if isinstance(codes, str) else "authentication_failed"
    )


def _authenticate_subject(
    token: str,
) -> tuple[User, SessionAuth | APIKey, delegation.DelegationClaims | None]:
    try:
        if token.startswith(KEY_PREFIX):
            return (*authenticate_api_key(token), None)
        if delegation.looks_like_delegation(token):
            return delegation.authenticate(token)
        return (*authenticate_access_token(token), None)
    except AuthenticationFailed as exc:
        raise _subject_error(exc) from exc


def _principal(user: User, auth: SessionAuth | APIKey) -> dict[str, Any]:
    if isinstance(auth, APIKey):
        return {
            "type": "api_key",
            "user_id": str(user.pk),
            "email": user.email,
            "display_name": user.display_name,
            "api_key_id": str(auth.pk),
            "api_key_prefix": auth.prefix,
            "session_id": None,
        }
    return {
        "type": "user",
        "user_id": str(user.pk),
        "email": user.email,
        "display_name": user.display_name,
        "api_key_id": None,
        "api_key_prefix": None,
        "session_id": str(auth.session.pk),
    }


class AuthorizeView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        serializer = AuthorizeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user, auth, claims = _authenticate_subject(data["token"])
        subject = SimpleNamespace(user=user, auth=auth)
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
            access = resolve_workspace_access(subject, workspace_id)
            if organization_id and access.organization.pk != organization_id:
                raise NotFound()
        elif organization_id:
            access = resolve_organization_access(subject, organization_id)

        permissions = set(access.permissions) if access else set()
        principal = _principal(user, auth)
        if claims is not None:
            permissions &= claims.scopes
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
            "permissions": sorted(permissions),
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
        user, auth, claims = _authenticate_subject(data["token"])
        if claims is not None:
            raise DelegationRefusedError(
                "A delegation cannot be delegated again.", code="redelegation_not_allowed"
            )
        access = resolve_workspace_access(
            SimpleNamespace(user=user, auth=auth), data["workspace_id"]
        )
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
            user=user,
            auth=auth,
            organization_id=access.organization.pk,
            workspace_id=data["workspace_id"],
            scopes=requested,
            service=service.name,
            reference=data["reference"],
            ttl_seconds=data["ttl_seconds"],
        )
        actor = (
            Actor(
                type=ActorType.API_KEY,
                id=str(auth.pk),
                label=f"{auth.prefix} ({user.email})",
                user_id=user.pk,
            )
            if isinstance(auth, APIKey)
            else Actor.for_user(user)
        )
        record_event(
            action="delegation.issued",
            actor=actor,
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
