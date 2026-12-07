"""Workflow definitions, publishing, runs, and feature flags: business rules (ADR-0036, ADR-0039).

Every change is audited in the same transaction. Definitions use optimistic locking (`revision`); runs are created
idempotently per workspace and idempotency key; the process instance's business key is the run ID, so a retried
start finds the instance it already created instead of starting a second one.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from nexus_control.accounts import delegation
from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.exceptions import ConflictError, ProblemError
from nexus_control.config import get_settings
from nexus_control.tenancy.models import Workspace
from nexus_control.workflows.bpmn import compile_bpmn, process_key
from nexus_control.workflows.bridge import bridge
from nexus_control.workflows.models import (
    FeatureFlag,
    RunStatus,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowVersion,
)
from nexus_control.workflows.templates import TEMPLATES
from nexus_control.workflows.validation import required_permissions, validate_graph

ACTIVE = (RunStatus.RUNNING, RunStatus.SUSPENDED)
FLAGS: dict[str, str] = {
    "workflows": "Visual workflows and BPMN business processes.",
    "workflow_http_requests": "HTTP Request nodes may call external APIs.",
    "rag_playground": "The RAG Playground in the Knowledge area.",
    "evaluations": "RAG evaluation datasets and runs.",
}
FLAG_DEFAULTS: dict[str, bool] = {
    "workflows": True,
    "workflow_http_requests": False,
    "rag_playground": True,
    "evaluations": True,
}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _audit(
    action: str, actor: Actor, workspace: Workspace, resource: str, pk: Any, **meta: Any
) -> None:
    record_event(
        action=action,
        actor=actor,
        organization_id=workspace.organization_id,
        workspace_id=workspace.pk,
        resource_type=resource,
        resource_id=pk,
        metadata=meta,
    )


def _graph_or_empty(graph: Any) -> dict[str, Any]:
    if graph is None:
        return {"nodes": [], "edges": [], "inputs": [], "outputs": []}
    if not isinstance(graph, dict):
        raise ValidationError({"graph": ["The graph must be an object."]})
    if len(_canonical(graph)) > 1_000_000:
        raise ValidationError({"graph": ["The graph is limited to 1 MB."]})
    return graph


# --- Definitions ----------------------------------------------------------------------------------------


def create_definition(
    *,
    workspace: Workspace,
    user: User,
    actor: Actor,
    name: str,
    description: str = "",
    graph: Any = None,
    template: str = "",
) -> WorkflowDefinition:
    if template:
        if template not in TEMPLATES:
            raise ValidationError({"template": ["Unknown template."]})
        graph = json.loads(json.dumps(TEMPLATES[template]["graph"]))
        description = description or str(TEMPLATES[template]["description"])
    try:
        with transaction.atomic():
            definition = WorkflowDefinition.objects.create(
                organization_id=workspace.organization_id,
                workspace=workspace,
                name=name.strip(),
                description=description.strip(),
                graph=_graph_or_empty(graph),
                template=template,
                created_by=user,
                updated_by=user,
            )
            _audit("workflow.created", actor, workspace, "workflow", definition.pk, name=definition.name,
                   template=template)  # fmt: skip
    except IntegrityError as exc:
        raise ConflictError(f"A workflow named {name!r} already exists.", code="conflict") from exc
    return definition


def update_definition(
    definition: WorkflowDefinition,
    *,
    user: User,
    actor: Actor,
    revision: int,
    changes: dict[str, Any],
) -> WorkflowDefinition:
    """Apply changes only if `revision` is still current (optimistic locking, DIST-008)."""
    values: dict[str, Any] = {
        "revision": F("revision") + 1,
        "updated_by": user,
        "updated_at": timezone.now(),
    }
    if "name" in changes:
        values["name"] = str(changes["name"]).strip()
    if "description" in changes:
        values["description"] = str(changes["description"]).strip()
    if "graph" in changes:
        values["graph"] = _graph_or_empty(changes["graph"])
    try:
        with transaction.atomic():
            updated = WorkflowDefinition.objects.filter(
                pk=definition.pk, revision=revision, deleted_at__isnull=True
            ).update(**values)
            if not updated:
                current = (
                    WorkflowDefinition.objects.filter(pk=definition.pk)
                    .values_list("revision", flat=True)
                    .first()
                )
                raise ConflictError(
                    "The workflow was changed by someone else; reload it and apply your changes again.",
                    code="revision_conflict",
                    extra={"current_revision": current},
                )
            _audit("workflow.updated", actor, definition.workspace, "workflow", definition.pk,
                   fields=sorted(changes), revision=revision + 1)  # fmt: skip
    except IntegrityError as exc:
        raise ConflictError("A workflow with this name already exists.", code="conflict") from exc
    definition.refresh_from_db()
    return definition


def delete_definition(definition: WorkflowDefinition, *, actor: Actor) -> None:
    with transaction.atomic():
        definition.deleted_at = timezone.now()
        definition.save(update_fields=["deleted_at"])
        _audit(
            "workflow.deleted",
            actor,
            definition.workspace,
            "workflow",
            definition.pk,
            name=definition.name,
        )


def _subprocess_keys(definition: WorkflowDefinition, graph: dict[str, Any]) -> dict[str, str]:
    keys: dict[str, str] = {}
    for node in graph.get("nodes", []):
        if node.get("type") != "subworkflow":
            continue
        target = str((node.get("config") or {}).get("workflow", ""))
        try:
            target_id = uuid.UUID(target)
        except ValueError as exc:
            raise ValidationError(
                {"graph": [f"Subworkflow {node['id']}: invalid workflow ID."]}
            ) from exc
        child = WorkflowDefinition.objects.filter(
            pk=target_id, workspace_id=definition.workspace_id, deleted_at__isnull=True
        ).first()
        if child is None or child.latest_version == 0 or child.pk == definition.pk:
            raise ValidationError(
                {
                    "graph": [
                        f"Subworkflow {node['id']}: the workflow must be another published workflow here."
                    ]
                }
            )
        keys[target] = process_key(child.pk)
    return keys


def publish(
    definition: WorkflowDefinition, *, user: User, actor: Actor, revision: int
) -> WorkflowVersion:
    """Validate, compile, deploy, and store an immutable version of the current draft."""
    if definition.revision != revision:
        raise ConflictError(
            "The workflow was changed since you loaded it; review the latest revision before publishing.",
            code="revision_conflict",
            extra={"current_revision": definition.revision},
        )
    graph = definition.graph
    problems = validate_graph(graph)
    if problems:
        raise ProblemError(
            "The workflow has problems; fix them before publishing.",
            code="invalid_workflow",
            extra={"problems": [problem.as_dict() for problem in problems]},
        )
    key = process_key(definition.pk)
    bpmn = compile_bpmn(
        graph, key=key, name=definition.name, subprocess_keys=_subprocess_keys(definition, graph)
    )
    deployment = bridge().deploy(
        key=key, name=definition.name, bpmn=bpmn, tenant=definition.workspace_id
    )
    with transaction.atomic():
        locked = WorkflowDefinition.objects.select_for_update().get(pk=definition.pk)
        number = locked.latest_version + 1
        version = WorkflowVersion.objects.create(
            definition=locked,
            number=number,
            graph=graph,
            bpmn=bpmn,
            process_key=key,
            process_definition_id=deployment.process_definition_id,
            deployment_id=deployment.deployment_id,
            checksum=hashlib.sha256(_canonical(graph).encode()).hexdigest(),
            required_permissions=required_permissions(graph),
            published_by=user,
        )
        locked.latest_version = number
        locked.save(update_fields=["latest_version"])
        _audit("workflow.published", actor, definition.workspace, "workflow", definition.pk, version=number,
               process_definition_id=deployment.process_definition_id)  # fmt: skip
    return version


# --- Runs -----------------------------------------------------------------------------------------------


def start_run(
    *,
    version: WorkflowVersion,
    workspace: Workspace,
    permissions: frozenset[str],
    user: User | None,
    actor: Actor,
    session_id: uuid.UUID | None,
    api_key_id: uuid.UUID | None,
    inputs: dict[str, Any],
    idempotency_key: str,
) -> tuple[WorkflowRun, bool]:
    """Start a run (or return the one this key already started). Returns `(run, created)`."""
    missing = sorted(set(version.required_permissions) - permissions)
    if missing:
        raise PermissionDenied(f"Starting this workflow needs: {', '.join(missing)}.")
    declared = {item["name"] for item in version.graph.get("inputs", []) if isinstance(item, dict)}
    unknown = sorted(set(inputs) - declared)
    if unknown:
        raise ValidationError({"inputs": [f"Unknown inputs: {', '.join(unknown)}."]})
    fingerprint = hashlib.sha256(
        _canonical({"version": str(version.pk), "inputs": inputs}).encode()
    ).hexdigest()
    existing = WorkflowRun.objects.filter(
        workspace=workspace, idempotency_key=idempotency_key
    ).first()
    created = existing is None
    if existing is not None:
        if existing.fingerprint != fingerprint:
            raise ConflictError(
                "This idempotency key was used for a different workflow start.",
                code="idempotency_conflict",
            )
        run = existing
    else:
        try:
            with transaction.atomic():
                run = WorkflowRun.objects.create(
                    organization_id=workspace.organization_id,
                    workspace=workspace,
                    version=version,
                    inputs=inputs,
                    idempotency_key=idempotency_key,
                    fingerprint=fingerprint,
                    started_by=user,
                    session_id=session_id,
                    api_key_id=api_key_id,
                )
                _audit("workflow.run_started", actor, workspace, "workflow_run", run.pk,
                       workflow_id=str(version.definition_id), version=version.number)  # fmt: skip
        except IntegrityError:  # a concurrent request with the same key won
            return start_run(
                version=version, workspace=workspace, permissions=permissions, user=user, actor=actor,
                session_id=session_id, api_key_id=api_key_id, inputs=inputs, idempotency_key=idempotency_key,
            )  # fmt: skip
    if not run.process_instance_id and run.status in ACTIVE:
        instance = bridge().start(
            process_definition_id=version.process_definition_id,
            business_key=str(run.pk),
            tenant=workspace.pk,
            variables={
                **inputs,
                "nexus_run_id": str(run.pk),
                "nexus_workspace_id": str(workspace.pk),
            },
        )
        WorkflowRun.objects.filter(pk=run.pk).update(process_instance_id=instance)
        run.process_instance_id = instance
    return run, created


def _outputs(run: WorkflowRun, variables: dict[str, Any]) -> dict[str, Any]:
    names = [
        item["name"] for item in run.version.graph.get("outputs", []) if isinstance(item, dict)
    ]
    return {name: variables[name] for name in names if name in variables}


def sync_run(run: WorkflowRun) -> dict[str, Any]:
    """Refresh a run's status and outputs from Flowable; returns the activity history for highlighting."""
    if not run.process_instance_id:
        return {"activities": []}
    history = bridge().history(run.process_instance_id)
    state = history["state"]
    if run.status in ACTIVE and state in {"completed", "cancelled", "running", "suspended"}:
        status = {"completed": RunStatus.COMPLETED, "cancelled": RunStatus.CANCELLED,
                  "running": RunStatus.RUNNING, "suspended": RunStatus.SUSPENDED}[state]  # fmt: skip
        if status != run.status:
            run.status = status
            if status in {RunStatus.COMPLETED, RunStatus.CANCELLED}:
                run.ended_at = timezone.now()
            run.outputs = _outputs(run, history["variables"])
            run.save(update_fields=["status", "ended_at", "outputs"])
            if status == RunStatus.COMPLETED:
                with transaction.atomic():
                    _audit("workflow.run_completed", Actor.system("workflow-bridge"), run.workspace,
                           "workflow_run", run.pk)  # fmt: skip
    return history


def cancel_run(run: WorkflowRun, *, actor: Actor, reason: str) -> WorkflowRun:
    if run.status not in ACTIVE:
        raise ConflictError(f"The run is already {run.status}.", code="run_finished")
    if run.process_instance_id:
        bridge().cancel(run.process_instance_id, reason or "cancelled")
    with transaction.atomic():
        WorkflowRun.objects.filter(pk=run.pk).update(
            status=RunStatus.CANCELLED, ended_at=timezone.now(), cancel_reason=reason[:500]
        )
        _audit(
            "workflow.run_cancelled",
            actor,
            run.workspace,
            "workflow_run",
            run.pk,
            reason=reason[:200],
        )
    run.refresh_from_db()
    return run


def set_suspended(run: WorkflowRun, *, actor: Actor, suspended: bool) -> WorkflowRun:
    expected = RunStatus.RUNNING if suspended else RunStatus.SUSPENDED
    if run.status != expected:
        raise ConflictError(f"The run is {run.status}.", code="invalid_state")
    bridge().set_suspended(run.process_instance_id, suspended)
    with transaction.atomic():
        WorkflowRun.objects.filter(pk=run.pk).update(
            status=RunStatus.SUSPENDED if suspended else RunStatus.RUNNING
        )
        _audit("workflow.run_paused" if suspended else "workflow.run_resumed", actor, run.workspace,
               "workflow_run", run.pk)  # fmt: skip
    run.refresh_from_db()
    return run


# --- Internal API for the workflow worker ----------------------------------------------------------------


def active_run(run_id: uuid.UUID) -> WorkflowRun:
    run = WorkflowRun.objects.select_related("version", "workspace").filter(pk=run_id).first()
    if run is None:
        raise NotFound("Workflow run not found.")
    return run


def run_delegation(run: WorkflowRun, *, service: str) -> delegation.IssuedDelegation:
    """A short delegation for one job, bound to the starter's session or API key (re-validated on use)."""
    if run.status not in ACTIVE:
        raise ConflictError(f"The run is {run.status}.", code="run_not_active")
    if run.started_by is None:
        raise ConflictError("The run has no starter to act for.", code="run_not_active")
    return delegation.issue_bound(
        user=run.started_by,
        session_id=run.session_id,
        api_key_id=run.api_key_id,
        organization_id=run.organization_id,
        workspace_id=run.workspace_id,
        scopes=frozenset(run.version.required_permissions),
        service=service,
        reference=f"workflow_run:{run.pk}",
        ttl_seconds=get_settings().workflow_delegation_ttl_seconds,
    )


def report(run: WorkflowRun, *, kind: str, details: dict[str, Any]) -> WorkflowRun:
    """Events reported by the worker: notifications, and failures that end the run."""
    actor = Actor.system("workflow-worker")
    with transaction.atomic():
        if kind == "notification":
            _audit("workflow.notification", actor, run.workspace, "workflow_run", run.pk,
                   node=str(details.get("node", ""))[:64], severity=str(details.get("severity", "info"))[:16],
                   message=str(details.get("message", ""))[:1000])  # fmt: skip
        elif kind == "failed":
            if run.status in ACTIVE:
                WorkflowRun.objects.filter(pk=run.pk).update(
                    status=RunStatus.FAILED,
                    ended_at=timezone.now(),
                    error={
                        key: details.get(key)
                        for key in ("node", "code", "message", "compensations")
                    },
                )
                _audit("workflow.run_failed", actor, run.workspace, "workflow_run", run.pk,
                       node=details.get("node"), code=details.get("code"))  # fmt: skip
        else:
            raise ValidationError({"kind": ["Unknown report kind."]})
    if kind == "failed" and run.process_instance_id:
        bridge().cancel(run.process_instance_id, f"failed: {details.get('code', 'error')}")
    run.refresh_from_db()
    return run


# --- Feature flags --------------------------------------------------------------------------------------


def flag_enabled(organization_id: uuid.UUID, workspace_id: uuid.UUID | None, key: str) -> bool:
    """Workspace override, else organization setting, else the default."""
    rows = {
        row.workspace_id: row.enabled
        for row in FeatureFlag.objects.filter(organization_id=organization_id, key=key)
    }
    if workspace_id is not None and workspace_id in rows:
        return rows[workspace_id]
    return rows.get(None, FLAG_DEFAULTS.get(key, False))


def set_flag(
    *,
    organization_id: uuid.UUID,
    workspace: Workspace | None,
    key: str,
    enabled: bool,
    user: User,
    actor: Actor,
) -> FeatureFlag:
    if key not in FLAGS:
        raise ValidationError({"key": [f"Unknown flag. Known flags: {', '.join(sorted(FLAGS))}."]})
    with transaction.atomic():
        flag, _ = FeatureFlag.objects.update_or_create(
            organization_id=organization_id,
            workspace=workspace,
            key=key,
            defaults={"enabled": enabled, "updated_by": user, "description": FLAGS[key]},
        )
        record_event(
            action="feature_flag.changed",
            actor=actor,
            organization_id=organization_id,
            workspace_id=workspace.pk if workspace else None,
            resource_type="feature_flag",
            resource_id=flag.pk,
            metadata={"key": key, "enabled": enabled},
        )
    return flag
