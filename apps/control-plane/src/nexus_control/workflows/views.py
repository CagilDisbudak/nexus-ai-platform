"""Workflow and feature flag endpoints (WF-001, WF-002, BPM-001, ADR-0036, ADR-0039).

Workspace-scoped: `/api/v1/workspaces/{workspace_id}/workflows/...`. Viewing needs `workflow:read`; editing and
publishing `workflow:manage`; starting, pausing, and cancelling runs `workflow:execute` plus every permission the
workflow's nodes need. Internal endpoints (`/internal/v1/workflow-runs/...`) serve the workflow worker.
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from nexus_control.accounts.authentication import SessionAuth
from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.common.exceptions import FeatureDisabledError
from nexus_control.iam.models import APIKey
from nexus_control.iam.permissions import OrganizationScopedView, WorkspaceScopedView
from nexus_control.internal.views import InternalView, current_service
from nexus_control.tenancy.models import Workspace
from nexus_control.workflows import services
from nexus_control.workflows.models import (
    FeatureFlag,
    RunStatus,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowVersion,
)
from nexus_control.workflows.nodes import catalog
from nexus_control.workflows.templates import TEMPLATES
from nexus_control.workflows.validation import required_permissions, validate_graph

WORKFLOW_SERVICE = "workflow-worker"


class DefinitionWriteSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, default=""
    )
    graph = serializers.JSONField(required=False, allow_null=True, default=None)
    template = serializers.ChoiceField(choices=sorted(TEMPLATES), required=False, default="")


class DefinitionUpdateSerializer(serializers.Serializer[Any]):
    revision = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    graph = serializers.JSONField(required=False)


class RevisionSerializer(serializers.Serializer[Any]):
    revision = serializers.IntegerField(min_value=1)


class RunStartSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, required=False)
    inputs = serializers.DictField(required=False, default=dict)
    idempotency_key = serializers.CharField(max_length=200, required=False)


def _user(request: Request) -> User | None:
    user = request.user
    return user if isinstance(user, User) else None


def _definition_out(definition: WorkflowDefinition, *, graph: bool = True) -> dict[str, Any]:
    problems = validate_graph(definition.graph)
    body: dict[str, Any] = {
        "id": str(definition.pk),
        "workspace_id": str(definition.workspace_id),
        "name": definition.name,
        "description": definition.description,
        "revision": definition.revision,
        "latest_version": definition.latest_version,
        "template": definition.template,
        "valid": not problems,
        "problems": [problem.as_dict() for problem in problems],
        "required_permissions": required_permissions(definition.graph),
        "created_at": definition.created_at.isoformat(),
        "updated_at": definition.updated_at.isoformat(),
    }
    if graph:
        body["graph"] = definition.graph
    return body


def _version_out(version: WorkflowVersion, *, bpmn: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(version.pk),
        "number": version.number,
        "process_key": version.process_key,
        "process_definition_id": version.process_definition_id,
        "checksum": version.checksum,
        "required_permissions": version.required_permissions,
        "published_at": version.published_at.isoformat(),
        "graph": version.graph,
    }
    if bpmn:
        body["bpmn"] = version.bpmn
    return body


def _run_out(run: WorkflowRun, history: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(run.pk),
        "workflow_id": str(run.version.definition_id),
        "version": run.version.number,
        "status": run.status,
        "process_instance_id": run.process_instance_id,
        "inputs": run.inputs,
        "outputs": run.outputs,
        "error": run.error,
        "idempotency_key": run.idempotency_key,
        "started_at": run.started_at.isoformat(),
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
        "cancel_reason": run.cancel_reason,
    }
    if history is not None:
        body["activities"] = history.get("activities", [])
    return body


class _WorkflowView(WorkspaceScopedView):
    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        workspace = self.workspace()
        # Feature flag `workflows` (ADR-0039): off hides the module; runs already started continue in the worker.
        if not services.flag_enabled(workspace.organization_id, workspace.pk, "workflows"):
            raise FeatureDisabledError(
                "Workflows are turned off for this workspace (feature flag workflows)."
            )

    def workspace(self) -> Workspace:
        access = self.get_access()
        if access.workspace is None:  # pragma: no cover - workspace views always resolve one
            raise NotFound()
        return access.workspace

    def definition(self) -> WorkflowDefinition:
        definition = WorkflowDefinition.objects.filter(
            pk=self.kwargs["workflow_id"], workspace=self.workspace(), deleted_at__isnull=True
        ).first()
        if definition is None:
            raise NotFound("Workflow not found.")
        return definition

    def run(self) -> WorkflowRun:
        run = (
            WorkflowRun.objects.select_related("version", "workspace")
            .filter(pk=self.kwargs["run_id"], workspace=self.workspace())
            .first()
        )
        if run is None:
            raise NotFound("Workflow run not found.")
        return run

    def manager(self) -> User:
        user = _user(self.request)
        if user is None:
            raise PermissionDenied(
                "Workflows are edited by people (API keys of users are accepted)."
            )
        return user


class NodeCatalogView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "workflow:read"}

    @extend_schema(
        operation_id="workflows_node_catalog", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any) -> Response:
        return Response(
            {
                "nodes": catalog(),
                "templates": [
                    {"key": key, "name": value["name"], "description": value["description"]}
                    for key, value in TEMPLATES.items()
                ],
            }
        )


class WorkflowListView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "workflow:read",
        "POST": "workflow:manage",
    }

    @extend_schema(operation_id="workflows_list", tags=["workflows"], responses=OpenApiTypes.OBJECT)
    def get(self, request: Request, workspace_id: Any) -> Response:
        rows = WorkflowDefinition.objects.filter(
            workspace=self.workspace(), deleted_at__isnull=True
        ).order_by("-updated_at")[:500]
        return Response([_definition_out(row, graph=False) for row in rows])

    @extend_schema(
        operation_id="workflows_create",
        request=DefinitionWriteSerializer,
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request: Request, workspace_id: Any) -> Response:
        serializer = DefinitionWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        definition = services.create_definition(
            workspace=self.workspace(),
            user=self.manager(),
            actor=Actor.from_request(request),
            **serializer.validated_data,
        )
        return Response(_definition_out(definition), status=status.HTTP_201_CREATED)


class WorkflowDetailView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "workflow:read",
        "PATCH": "workflow:manage",
        "DELETE": "workflow:manage",
    }

    @extend_schema(
        operation_id="workflows_retrieve", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        return Response(_definition_out(self.definition()))

    @extend_schema(
        operation_id="workflows_update",
        request=DefinitionUpdateSerializer,
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
    )
    def patch(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        serializer = DefinitionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        revision = data.pop("revision")
        definition = services.update_definition(
            self.definition(),
            user=self.manager(),
            actor=Actor.from_request(request),
            revision=revision,
            changes=data,
        )
        return Response(_definition_out(definition))

    @extend_schema(
        operation_id="workflows_destroy", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def delete(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        services.delete_definition(self.definition(), actor=Actor.from_request(request))
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkflowValidateView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": "workflow:read"}

    @extend_schema(
        operation_id="workflows_validate",
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
        request=OpenApiTypes.OBJECT,
    )
    def post(self, request: Request, workspace_id: Any) -> Response:
        graph = request.data.get("graph") if isinstance(request.data, dict) else None
        problems = validate_graph(graph)
        return Response(
            {
                "valid": not problems,
                "problems": [problem.as_dict() for problem in problems],
                "required_permissions": required_permissions(graph)
                if isinstance(graph, dict)
                else [],
            }
        )


class WorkflowPublishView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": "workflow:manage"}

    @extend_schema(
        operation_id="workflows_publish",
        request=RevisionSerializer,
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        serializer = RevisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = services.publish(
            self.definition(),
            user=self.manager(),
            actor=Actor.from_request(request),
            revision=serializer.validated_data["revision"],
        )
        return Response(_version_out(version, bpmn=True), status=status.HTTP_201_CREATED)


class WorkflowVersionListView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "workflow:read"}

    @extend_schema(
        operation_id="workflows_versions", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        versions = self.definition().versions.order_by("-number")
        return Response([_version_out(version, bpmn=True) for version in versions])


class WorkflowExportView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "workflow:read"}

    @extend_schema(
        operation_id="workflows_export", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        definition = self.definition()
        return Response(
            {
                "format": "nexus-workflow",
                "format_version": 1,
                "name": definition.name,
                "description": definition.description,
                "graph": definition.graph,
            }
        )


class WorkflowRunListView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": "workflow:read",
        "POST": "workflow:execute",
    }

    @extend_schema(
        operation_id="workflow_runs_list", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        runs = (
            WorkflowRun.objects.select_related("version")
            .filter(workspace=self.workspace(), version__definition=self.definition())
            .order_by("-started_at")[:200]
        )
        return Response([_run_out(run) for run in runs])

    @extend_schema(
        operation_id="workflow_runs_start",
        request=RunStartSerializer,
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request: Request, workspace_id: Any, workflow_id: Any) -> Response:
        serializer = RunStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        definition = self.definition()
        number = data.get("version", definition.latest_version)
        version = definition.versions.filter(number=number).first()
        if version is None:
            raise ValidationError({"version": ["Publish the workflow before running it."]})
        auth = request.auth
        session_id = auth.session.pk if isinstance(auth, SessionAuth) else None
        api_key_id = auth.pk if isinstance(auth, APIKey) else None
        user = _user(request)
        if user is None or (session_id is None and api_key_id is None):
            raise PermissionDenied(
                "Workflow runs act for a person; service accounts cannot start them yet."
            )
        run, created = services.start_run(
            version=version,
            workspace=self.workspace(),
            permissions=self.get_access().permissions,
            user=user,
            actor=Actor.from_request(request),
            session_id=session_id,
            api_key_id=api_key_id,
            inputs=data.get("inputs") or {},
            idempotency_key=data.get("idempotency_key") or str(uuid.uuid4()),
        )
        return Response(
            _run_out(run), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class WorkflowRunDetailView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"GET": "workflow:read"}

    @extend_schema(
        operation_id="workflow_runs_retrieve", tags=["workflows"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, workspace_id: Any, run_id: Any) -> Response:
        run = self.run()
        history = services.sync_run(run)
        return Response({**_run_out(run, history), "graph": run.version.graph})


class WorkflowRunActionView(_WorkflowView):
    required_permissions: ClassVar[dict[str, str | None]] = {"POST": "workflow:execute"}

    @extend_schema(
        operation_id="workflow_runs_action",
        tags=["workflows"],
        responses=OpenApiTypes.OBJECT,
        request=OpenApiTypes.OBJECT,
    )
    def post(self, request: Request, workspace_id: Any, run_id: Any, action: str) -> Response:
        run = self.run()
        actor = Actor.from_request(request)
        if action == "cancel":
            reason = (
                str((request.data or {}).get("reason", ""))
                if isinstance(request.data, dict)
                else ""
            )
            run = services.cancel_run(run, actor=actor, reason=reason)
        elif action in {"pause", "resume"}:
            run = services.set_suspended(run, actor=actor, suspended=action == "pause")
        else:
            raise NotFound()
        return Response(_run_out(run))


class FeatureFlagView(OrganizationScopedView):
    required_permissions: ClassVar[dict[str, str | None]] = {
        "GET": None,
        "PUT": "feature_flag:manage",
    }

    @extend_schema(
        operation_id="feature_flags", tags=["feature-flags"], responses=OpenApiTypes.OBJECT
    )
    def get(self, request: Request, organization_id: Any) -> Response:
        rows = FeatureFlag.objects.filter(organization_id=organization_id)
        overrides: dict[str, dict[str, bool]] = {}
        organization: dict[str, bool] = {}
        for row in rows:
            if row.workspace_id is None:
                organization[row.key] = row.enabled
            else:
                overrides.setdefault(row.key, {})[str(row.workspace_id)] = row.enabled
        return Response(
            [
                {
                    "key": key,
                    "description": description,
                    "default": services.FLAG_DEFAULTS[key],
                    "enabled": organization.get(key, services.FLAG_DEFAULTS[key]),
                    "workspace_overrides": overrides.get(key, {}),
                }
                for key, description in services.FLAGS.items()
            ]
        )

    @extend_schema(
        operation_id="feature_flags_set",
        tags=["feature-flags"],
        responses=OpenApiTypes.OBJECT,
        request=OpenApiTypes.OBJECT,
    )
    def put(self, request: Request, organization_id: Any) -> Response:
        data = request.data if isinstance(request.data, dict) else {}
        key, enabled = data.get("key"), data.get("enabled")
        if not isinstance(key, str) or not isinstance(enabled, bool):
            raise ValidationError({"detail": ["Provide key (text) and enabled (boolean)."]})
        workspace = None
        if data.get("workspace_id"):
            workspace = Workspace.objects.filter(
                pk=data["workspace_id"], organization_id=organization_id
            ).first()
            if workspace is None:
                raise NotFound("Workspace not found.")
        user = _user(request)
        if user is None:
            raise PermissionDenied("Feature flags are changed by people.")
        flag = services.set_flag(
            organization_id=uuid.UUID(str(organization_id)),
            workspace=workspace,
            key=key,
            enabled=enabled,
            user=user,
            actor=Actor.from_request(request),
        )
        return Response(
            {"key": flag.key, "enabled": flag.enabled, "workspace_id": data.get("workspace_id")}
        )


# --- Internal (workflow worker) -------------------------------------------------------------------------


def _worker_run(request: Request, run_id: Any) -> WorkflowRun:
    if current_service(request).name != WORKFLOW_SERVICE:
        raise PermissionDenied("Only the workflow worker may use this endpoint.")
    return services.active_run(uuid.UUID(str(run_id)))


class InternalRunView(InternalView):
    @extend_schema(exclude=True)
    def get(self, request: Request, run_id: Any) -> Response:
        run = _worker_run(request, run_id)
        return Response(
            {
                **_run_out(run),
                "organization_id": str(run.organization_id),
                "workspace_id": str(run.workspace_id),
                "graph": run.version.graph,
                "active": run.status in services.ACTIVE,
                "http_requests_enabled": services.flag_enabled(
                    run.organization_id, run.workspace_id, "workflow_http_requests"
                ),
            }
        )


class InternalRunDelegationView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request, run_id: Any) -> Response:
        run = _worker_run(request, run_id)
        issued = services.run_delegation(run, service=WORKFLOW_SERVICE)
        return Response(
            {"token": issued.token, "expires_at": issued.claims.expires_at.isoformat()},
            status=status.HTTP_201_CREATED,
        )


class InternalRunReportView(InternalView):
    @extend_schema(exclude=True)
    def post(self, request: Request, run_id: Any) -> Response:
        run = _worker_run(request, run_id)
        data = request.data if isinstance(request.data, dict) else {}
        run = services.report(
            run, kind=str(data.get("kind", "")), details=dict(data.get("details") or {})
        )
        return Response({"status": run.status})


class InternalFlagView(InternalView):
    @extend_schema(exclude=True)
    def get(self, request: Request) -> Response:
        try:
            organization = uuid.UUID(str(request.query_params.get("organization_id")))
            workspace_value = request.query_params.get("workspace_id")
            workspace = uuid.UUID(workspace_value) if workspace_value else None
        except ValueError as exc:
            raise ValidationError(
                {"detail": ["organization_id and workspace_id must be UUIDs."]}
            ) from exc
        key = str(request.query_params.get("key", ""))
        if key not in services.FLAGS:
            raise NotFound("Unknown flag.")
        return Response(
            {"key": key, "enabled": services.flag_enabled(organization, workspace, key)}
        )


ACTIVE_STATUSES = [RunStatus.RUNNING, RunStatus.SUSPENDED]
