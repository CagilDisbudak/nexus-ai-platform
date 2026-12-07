"""Workflow definitions, publishing, runs, the worker's internal API, and feature flags (WF-002, BPM-001,
DIST-001, DIST-008). The Flowable bridge is replaced at its client boundary; the real bridge is exercised by the
workflow worker's integration tests and the end-to-end test."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from rest_framework.test import APIClient

from nexus_control.workflows import services
from nexus_control.workflows.bridge import Deployment, WorkflowsUnavailableError
from nexus_control.workflows.models import WorkflowRun
from tests.helpers import default_workspace

pytestmark = pytest.mark.django_db


class FakeBridge:
    def __init__(self) -> None:
        self.deployed: list[dict[str, Any]] = []
        self.started: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.suspended: list[tuple[str, bool]] = []
        self.state = "running"
        self.variables: dict[str, Any] = {}

    def deploy(self, *, key: str, name: str, bpmn: str, tenant: uuid.UUID) -> Deployment:
        self.deployed.append({"key": key, "name": name, "bpmn": bpmn, "tenant": tenant})
        return Deployment(f"dep-{len(self.deployed)}", f"{key}:{len(self.deployed)}:x")

    def start(self, *, process_definition_id: str, business_key: str, tenant: uuid.UUID,
              variables: dict[str, Any]) -> str:  # fmt: skip
        for started in self.started:
            if started["business_key"] == business_key:
                return str(started["id"])
        self.started.append(
            {"id": f"pi-{len(self.started) + 1}", "definition": process_definition_id,
             "business_key": business_key, "tenant": tenant, "variables": variables}
        )  # fmt: skip
        return f"pi-{len(self.started)}"

    def cancel(self, process_instance_id: str, reason: str) -> None:
        self.cancelled.append(process_instance_id)

    def set_suspended(self, process_instance_id: str, suspended: bool) -> None:
        self.suspended.append((process_instance_id, suspended))

    def history(self, process_instance_id: str) -> dict[str, Any]:
        return {
            "state": self.state,
            "activities": [
                {
                    "id": "start",
                    "type": "startEvent",
                    "name": None,
                    "started_at": "t",
                    "ended_at": "t",
                }
            ],
            "variables": self.variables,
        }


@pytest.fixture
def fake_bridge(monkeypatch: pytest.MonkeyPatch) -> FakeBridge:
    fake = FakeBridge()
    monkeypatch.setattr(services, "bridge", lambda: fake)
    return fake


@pytest.fixture
def team(make_user: Any, make_org: Any, add_member: Any, login: Any) -> dict[str, Any]:
    admin = make_user(email="admin@example.com")
    organization = make_org(admin)
    workspace = default_workspace(organization)
    engineer, developer, viewer = (
        make_user(email=f"{n}@example.com") for n in ("eng", "dev", "view")
    )
    add_member(organization, engineer, admin=admin, roles=[("ai_engineer", workspace)])
    add_member(organization, developer, admin=admin, roles=[("developer", workspace)])
    add_member(organization, viewer, admin=admin, roles=[("viewer", workspace)])
    return {
        "organization": organization,
        "workspace": workspace,
        "admin": login(admin).client,
        "engineer": login(engineer).client,
        "developer": login(developer).client,
        "viewer": login(viewer).client,
        "base": f"/api/v1/workspaces/{workspace.pk}/workflows",
        "runs": f"/api/v1/workspaces/{workspace.pk}/workflow-runs",
    }


def _create(client: APIClient, base: str, **body: Any) -> dict[str, Any]:
    response = client.post(base, {"name": "Document approval", "template": "document_approval", **body},
                           format="json")  # fmt: skip
    assert response.status_code == 201, response.content
    return dict(response.json())


def test_drafts_use_optimistic_locking(team: dict[str, Any]) -> None:
    client, base = team["engineer"], team["base"]
    created = _create(client, base)
    assert created["valid"] is True
    assert created["revision"] == 1
    assert created["required_permissions"] == [
        "knowledge:query", "model:invoke", "tool:execute_write", "workflow:execute",
    ]  # fmt: skip
    url = f"{base}/{created['id']}"
    first = client.patch(url, {"revision": 1, "description": "v2"}, format="json")
    assert first.status_code == 200
    assert first.json()["revision"] == 2
    stale = client.patch(url, {"revision": 1, "description": "lost update"}, format="json")
    assert stale.status_code == 409
    assert stale.json()["code"] == "revision_conflict"
    assert stale.json()["current_revision"] == 2
    assert client.get(url).json()["description"] == "v2"
    broken = client.patch(url, {"revision": 2, "graph": {"nodes": [], "edges": []}}, format="json")
    assert broken.json()["valid"] is False
    assert {p["code"] for p in broken.json()["problems"]} >= {"start_count", "no_end"}
    assert team["developer"].post(base, {"name": "x"}, format="json").status_code == 403
    assert team["viewer"].get(url).status_code == 200
    exported = client.get(f"{url}/export").json()
    assert exported["format"] == "nexus-workflow"
    duplicate = client.post(base, {"name": "Document approval"}, format="json")
    assert duplicate.status_code == 409


def test_publish_validates_compiles_and_deploys_per_workspace(
    team: dict[str, Any], fake_bridge: FakeBridge
) -> None:
    client, base = team["engineer"], team["base"]
    created = _create(client, base)
    url = f"{base}/{created['id']}"
    stale = client.post(f"{url}/publish", {"revision": 7}, format="json")
    assert stale.status_code == 409
    published = client.post(f"{url}/publish", {"revision": 1}, format="json")
    assert published.status_code == 201, published.content
    version = published.json()
    assert version["number"] == 1
    assert version["process_key"] == f"wf_{uuid.UUID(created['id']).hex}"
    assert "<process" in version["bpmn"]
    assert fake_bridge.deployed[0]["tenant"] == team["workspace"].pk
    client.patch(url, {"revision": 1, "graph": {"nodes": [], "edges": []}}, format="json")
    invalid = client.post(f"{url}/publish", {"revision": 2}, format="json")
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "invalid_workflow"
    assert len(invalid.json()["problems"]) >= 2
    assert len(client.get(f"{url}/versions").json()) == 1


def test_runs_are_idempotent_permission_checked_and_synced(
    team: dict[str, Any], fake_bridge: FakeBridge
) -> None:
    engineer, developer, viewer = team["engineer"], team["developer"], team["viewer"]
    created = _create(engineer, team["base"])
    url = f"{team['base']}/{created['id']}"
    not_published = developer.post(f"{url}/runs", {}, format="json")
    assert not_published.status_code == 400
    engineer.post(f"{url}/publish", {"revision": 1}, format="json")
    body = {"inputs": {"document_text": "Policy draft"}, "idempotency_key": "doc-42"}
    assert viewer.post(f"{url}/runs", body, format="json").status_code == 403
    first = developer.post(f"{url}/runs", body, format="json")
    assert first.status_code == 201, first.content
    again = developer.post(f"{url}/runs", body, format="json")
    assert again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    assert len(fake_bridge.started) == 1
    started = fake_bridge.started[0]
    assert started["business_key"] == first.json()["id"]
    assert started["tenant"] == team["workspace"].pk
    assert started["variables"]["document_text"] == "Policy draft"
    conflict = developer.post(
        f"{url}/runs",
        {"inputs": {"document_text": "Other"}, "idempotency_key": "doc-42"},
        format="json",
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "idempotency_conflict"
    unknown = developer.post(f"{url}/runs", {"inputs": {"surprise": 1}}, format="json")
    assert unknown.status_code == 400
    run_url = f"{team['runs']}/{first.json()['id']}"
    running = developer.get(run_url).json()
    assert running["status"] == "running"
    assert running["activities"][0]["id"] == "start"
    fake_bridge.state = "completed"
    fake_bridge.variables = {"summary": "A summary", "internal": "hidden"}
    done = developer.get(run_url).json()
    assert done["status"] == "completed"
    assert done["outputs"] == {"summary": "A summary"}
    assert developer.post(f"{run_url}/cancel", {}, format="json").status_code == 409


def test_cancel_pause_and_resume(team: dict[str, Any], fake_bridge: FakeBridge) -> None:
    engineer = team["engineer"]
    created = _create(engineer, team["base"])
    url = f"{team['base']}/{created['id']}"
    engineer.post(f"{url}/publish", {"revision": 1}, format="json")
    run = engineer.post(f"{url}/runs", {"inputs": {}}, format="json").json()
    run_url = f"{team['runs']}/{run['id']}"
    assert engineer.post(f"{run_url}/pause", {}, format="json").json()["status"] == "suspended"
    assert engineer.post(f"{run_url}/resume", {}, format="json").json()["status"] == "running"
    cancelled = engineer.post(f"{run_url}/cancel", {"reason": "Not needed"}, format="json").json()
    assert cancelled["status"] == "cancelled"
    assert fake_bridge.cancelled == [run["process_instance_id"]]
    assert fake_bridge.suspended == [
        (run["process_instance_id"], True),
        (run["process_instance_id"], False),
    ]


def test_worker_internal_api(
    team: dict[str, Any], fake_bridge: FakeBridge, internal_clients: dict[str, APIClient]
) -> None:
    engineer = team["engineer"]
    created = _create(engineer, team["base"])
    url = f"{team['base']}/{created['id']}"
    engineer.post(f"{url}/publish", {"revision": 1}, format="json")
    run = engineer.post(f"{url}/runs", {"inputs": {}}, format="json").json()
    worker, other = internal_clients["workflow-worker"], internal_clients["agent-engine"]
    context = worker.get(f"/internal/v1/workflow-runs/{run['id']}")
    assert context.status_code == 200
    assert context.json()["graph"]["nodes"][0]["id"] == "start"
    assert context.json()["active"] is True
    assert context.json()["http_requests_enabled"] is False
    assert other.get(f"/internal/v1/workflow-runs/{run['id']}").status_code == 403
    issued = worker.post(f"/internal/v1/workflow-runs/{run['id']}/delegation")
    assert issued.status_code == 201
    token = issued.json()["token"]
    authorized = worker.post(
        "/internal/v1/authorize",
        {"token": token, "workspace_id": str(team["workspace"].pk)},
        format="json",
    )
    assert authorized.status_code == 200, authorized.content
    assert set(authorized.json()["permissions"]) <= {
        "knowledge:query", "model:invoke", "tool:execute_write", "workflow:execute",
    }  # fmt: skip
    notified = worker.post(
        f"/internal/v1/workflow-runs/{run['id']}/report",
        {"kind": "notification", "details": {"node": "n", "message": "hello"}},
        format="json",
    )
    assert notified.json()["status"] == "running"
    failed = worker.post(
        f"/internal/v1/workflow-runs/{run['id']}/report",
        {
            "kind": "failed",
            "details": {
                "node": "summarize",
                "code": "model_error",
                "message": "boom",
                "compensations": ["none needed"],
            },
        },
        format="json",
    )
    assert failed.json()["status"] == "failed"
    assert fake_bridge.cancelled == [run["process_instance_id"]]
    stored = WorkflowRun.objects.get(pk=run["id"])
    assert stored.error["code"] == "model_error"
    refused = worker.post(f"/internal/v1/workflow-runs/{run['id']}/delegation")
    assert refused.status_code == 409
    assert refused.json()["code"] == "run_not_active"


def test_workflows_are_tenant_scoped(
    team: dict[str, Any], make_user: Any, make_org: Any, login: Any, fake_bridge: FakeBridge
) -> None:
    created = _create(team["engineer"], team["base"])
    stranger = make_user(email="stranger@example.com")
    other = make_org(stranger, name="Globex", slug="globex")
    client = login(stranger).client
    foreign = f"/api/v1/workspaces/{default_workspace(other).pk}/workflows/{created['id']}"
    assert client.get(foreign).status_code == 404
    assert client.get(f"{team['base']}/{created['id']}").status_code == 404


def test_publishing_without_a_bridge_is_unavailable(
    team: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable() -> None:
        raise WorkflowsUnavailableError()

    monkeypatch.setattr(services, "bridge", unavailable)
    created = _create(team["engineer"], team["base"])
    response = team["engineer"].post(
        f"{team['base']}/{created['id']}/publish", {"revision": 1}, format="json"
    )
    assert response.status_code == 503
    assert response.json()["code"] == "workflows_unavailable"


def test_feature_flags(team: dict[str, Any], internal_clients: dict[str, APIClient]) -> None:
    organization, workspace = team["organization"], team["workspace"]
    url = f"/api/v1/organizations/{organization.pk}/feature-flags"
    flags = {flag["key"]: flag for flag in team["developer"].get(url).json()}
    assert flags["workflows"]["enabled"] is True
    assert flags["workflow_http_requests"]["enabled"] is False
    assert (
        team["developer"]
        .put(url, {"key": "workflows", "enabled": False}, format="json")
        .status_code
        == 403
    )
    assert (
        team["admin"].put(url, {"key": "nope", "enabled": True}, format="json").status_code == 400
    )
    assert team["admin"].put(url, {"key": "workflow_http_requests", "enabled": True},
                             format="json").status_code == 200  # fmt: skip
    override = {
        "key": "workflow_http_requests",
        "enabled": False,
        "workspace_id": str(workspace.pk),
    }
    assert team["admin"].put(url, override, format="json").status_code == 200
    check = internal_clients["workflow-worker"].get(
        "/internal/v1/feature-flags",
        {
            "organization_id": str(organization.pk),
            "workspace_id": str(workspace.pk),
            "key": "workflow_http_requests",
        },
    )
    assert check.json()["enabled"] is False  # the workspace override wins
    organization_wide = internal_clients["workflow-worker"].get(
        "/internal/v1/feature-flags",
        {"organization_id": str(organization.pk), "key": "workflow_http_requests"},
    )
    assert organization_wide.json()["enabled"] is True
    flags = {flag["key"]: flag for flag in team["admin"].get(url).json()}
    assert flags["workflow_http_requests"]["workspace_overrides"] == {str(workspace.pk): False}


def test_turning_workflows_off_hides_the_module(team: dict[str, Any]) -> None:
    organization, workspace = team["organization"], team["workspace"]
    url = f"/api/v1/organizations/{organization.pk}/feature-flags"
    assert team["engineer"].get(team["base"]).status_code == 200
    off = {"key": "workflows", "enabled": False, "workspace_id": str(workspace.pk)}
    assert team["admin"].put(url, off, format="json").status_code == 200

    listed = team["engineer"].get(team["base"])
    created = team["engineer"].post(team["base"], {"name": "x"}, format="json")

    assert (listed.status_code, listed.json()["code"]) == (403, "feature_disabled")
    assert created.status_code == 403
    on = {**off, "enabled": True}
    assert team["admin"].put(url, on, format="json").status_code == 200
    assert team["engineer"].get(team["base"]).status_code == 200
