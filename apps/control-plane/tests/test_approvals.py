"""Approval center: internal request/consume APIs, human decisions, expiry, replay, and immutability."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from django.core.management import call_command
from django.db import ProgrammingError, connection, connections, transaction
from rest_framework.test import APIClient

from nexus_control.approvals import services
from nexus_control.approvals.hashing import action_hash
from nexus_control.approvals.models import (
    ApprovalDecision,
    ApprovalRequest,
    DecisionKind,
    ImmutableApprovalError,
)
from nexus_control.audit.actors import Actor
from nexus_control.audit.models import AuditEvent
from nexus_control.tenancy.models import Organization, Workspace
from tests.conftest import Clock, Session
from tests.helpers import create_approval, default_workspace

pytestmark = pytest.mark.django_db

ARGUMENTS = {"title": "Printer on fire", "priority": "high", "tags": ["facilities", "urgent"]}


@dataclass
class World:
    organization: Organization
    workspace: Workspace
    admin: Session
    developer: Session
    reviewer: Session
    operator: Session
    viewer: Session
    outsider: Session
    hub: APIClient
    agents: APIClient
    gateway: APIClient

    @property
    def base(self) -> str:
        return f"/api/v1/organizations/{self.organization.pk}/approvals"


@pytest.fixture
def world(
    make_user: Any,
    make_org: Any,
    add_member: Any,
    login: Any,
    internal_clients: dict[str, APIClient],
) -> World:
    admin = make_user(email="admin@acme.example")
    organization = make_org(admin, name="Acme")
    people = {}
    for role in ("developer", "security_reviewer", "operator", "viewer"):
        person = make_user(email=f"{role}@acme.example")
        add_member(organization, person, admin=admin, roles=[(role, None)])
        people[role] = login(person)
    stranger = make_user(email="outsider@globex.example")
    make_org(stranger, name="Globex")
    return World(
        organization=organization,
        workspace=default_workspace(organization),
        admin=login(admin),
        developer=people["developer"],
        reviewer=people["security_reviewer"],
        operator=people["operator"],
        viewer=people["viewer"],
        outsider=login(stranger),
        hub=internal_clients["mcp-hub"],
        agents=internal_clients["agent-engine"],
        gateway=internal_clients["llm-gateway"],
    )


def make_action(
    organization: Organization, workspace: Workspace, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "organization_id": str(organization.pk),
        "workspace_id": str(workspace.pk),
        "server": "service-desk",
        "tool": "create_ticket",
        "arguments": ARGUMENTS if arguments is None else arguments,
    }


def approval_body(
    world: World, token: str, *, workspace: Workspace | None = None, **overrides: Any
) -> dict[str, Any]:
    workspace = workspace or world.workspace
    arguments = overrides.pop("arguments", ARGUMENTS)
    action = overrides.pop("action", make_action(world.organization, workspace, arguments))
    body: dict[str, Any] = {
        "token": token,
        "workspace_id": str(workspace.pk),
        "idempotency_key": f"exec:{uuid.uuid4()}",
        "action": action,
        "action_hash": action_hash(action),
        "tool": "service-desk/create_ticket",
        "target_resource": "service-desk:tickets",
        "arguments": arguments,
        "expected_effects": "Creates a ticket in the external service desk.",
        "risk_category": "external_write",
        "evidence": "The user asked the agent to report the incident.",
        "execution_id": str(uuid.uuid4()),
        "agent_key": "support-agent",
    }
    body.update(overrides)
    return body


def request_approval(world: World, token: str, **overrides: Any) -> Any:
    return world.hub.post(
        "/internal/v1/approvals", approval_body(world, token, **overrides), format="json"
    )


def created(world: World, token: str | None = None, **overrides: Any) -> dict[str, Any]:
    response = request_approval(world, token or world.developer.access, **overrides)
    assert response.status_code == 201, response.content
    return dict(response.json())


def consume(world: World, approval: dict[str, Any], token: str, digest: str | None = None) -> Any:
    return world.hub.post(
        f"/internal/v1/approvals/{approval['id']}/consume",
        {"token": token, "action_hash": digest or approval["action_hash"]},
        format="json",
    )


def decide(session: Session, world: World, approval: dict[str, Any], verb: str, **body: Any) -> Any:
    return session.client.post(f"{world.base}/{approval['id']}/{verb}", body, format="json")


def api_key(session: Session, organization: Organization, scopes: list[str]) -> str:
    response = session.client.post(
        f"/api/v1/organizations/{organization.pk}/api-keys",
        {"name": "automation", "scopes": scopes},
        format="json",
    )
    assert response.status_code == 201, response.content
    return str(response.json()["token"])


def delegation_token(
    world: World, session: Session, scopes: list[str], workspace: Workspace | None = None
) -> str:
    response = world.agents.post(
        "/internal/v1/delegations",
        {
            "token": session.access,
            "workspace_id": str((workspace or world.workspace).pk),
            "scopes": scopes,
            "ttl_seconds": 600,
            "reference": "execution-1",
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    return str(response.json()["token"])


def test_canonical_action_hash_is_order_independent_and_unicode_exact() -> None:
    first = {"b": 1, "a": {"y": "ä", "x": [1, 2]}}
    second = {"a": {"x": [1, 2], "y": "ä"}, "b": 1}
    assert action_hash(first) == action_hash(second)
    # sha256('{"a":{"x":[1,2],"y":"ä"},"b":1}') with UTF-8, sorted keys, and no whitespace
    import hashlib

    expected = hashlib.sha256('{"a":{"x":[1,2],"y":"ä"},"b":1}'.encode()).hexdigest()
    assert action_hash(first) == expected
    assert action_hash({**first, "b": 2}) != expected


class TestInternalRequest:
    def test_create_records_the_exact_action_history_and_audit(self, world: World) -> None:
        body = approval_body(world, world.developer.access)
        response = world.hub.post("/internal/v1/approvals", body, format="json")
        assert response.status_code == 201, response.content
        approval = response.json()
        assert approval["status"] == "pending"
        assert approval["action"] == body["action"]
        assert approval["arguments"] == ARGUMENTS
        assert approval["action_hash"] == body["action_hash"]
        assert approval["organization_id"] == str(world.organization.pk)
        assert approval["workspace_id"] == str(world.workspace.pk)
        assert approval["requested_by"] == {
            "type": "user",
            "id": str(world.developer.user.pk),
            "label": "developer@acme.example",
        }
        assert approval["requesting_service"] == "mcp-hub"
        assert approval["required_permission"] == "approval:approve"
        assert approval["separation_of_duties"] is True
        assert approval["decided_by"] is None
        assert approval["consumed_at"] is None
        assert approval["execution_id"] == body["execution_id"]
        assert approval["agent_key"] == "support-agent"
        stored = ApprovalRequest.objects.get(pk=approval["id"])
        assert 86390 <= (stored.expires_at - stored.created_at).total_seconds() <= 86400
        assert list(stored.decisions.values_list("decision", flat=True)) == ["requested"]
        event = AuditEvent.objects.get(action="approval.requested")
        assert str(event.approval_id) == approval["id"]
        assert str(event.execution_id) == body["execution_id"]
        assert event.metadata["requesting_service"] == "mcp-hub"
        assert world.developer.access not in str(event.metadata)

        read = world.agents.get(f"/internal/v1/approvals/{approval['id']}")
        assert read.status_code == 200
        detail = read.json()
        assert [d["decision"] for d in detail.pop("decisions")] == ["requested"]
        assert detail == approval

    def test_idempotent_creation(self, world: World) -> None:
        body = approval_body(world, world.developer.access, idempotency_key="exec-1:call-1")
        first = world.hub.post("/internal/v1/approvals", body, format="json")
        again = world.hub.post("/internal/v1/approvals", body, format="json")
        assert first.status_code == 201
        assert again.status_code == 200
        assert again.json()["id"] == first.json()["id"]
        assert ApprovalRequest.objects.count() == 1

        changed = approval_body(
            world,
            world.developer.access,
            idempotency_key="exec-1:call-1",
            arguments={**ARGUMENTS, "priority": "low"},
        )
        conflict = world.hub.post("/internal/v1/approvals", changed, format="json")
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "idempotency_conflict"
        # The same key from another requester is a conflict too, even for the same action.
        other = world.hub.post(
            "/internal/v1/approvals", {**body, "token": world.admin.access}, format="json"
        )
        assert other.status_code == 409

    def test_action_validation(self, world: World) -> None:
        token = world.developer.access
        tampered = approval_body(world, token)
        tampered["action_hash"] = action_hash({**tampered["action"], "tool": "delete_ticket"})
        mismatch = world.hub.post("/internal/v1/approvals", tampered, format="json")
        assert mismatch.status_code == 400
        assert mismatch.json()["code"] == "action_hash_mismatch"

        shown = approval_body(world, token)
        shown["arguments"] = {**ARGUMENTS, "priority": "low"}
        assert world.hub.post("/internal/v1/approvals", shown, format="json").status_code == 400

        other_org = make_action(world.organization, world.workspace)
        other_org["organization_id"] = str(uuid.uuid4())
        scope = request_approval(world, token, action=other_org)
        assert scope.status_code == 400
        assert scope.json()["code"] == "action_scope_mismatch"

        extra = {**make_action(world.organization, world.workspace), "risk": "low"}
        assert request_approval(world, token, action=extra).status_code == 400
        not_object = {**make_action(world.organization, world.workspace), "arguments": [1]}
        assert request_approval(world, token, action=not_object, arguments={}).status_code == 400
        blank_tool = {**make_action(world.organization, world.workspace), "tool": ""}
        assert request_approval(world, token, action=blank_tool).status_code == 400
        assert request_approval(world, token, tool="service-desk/delete_ticket").status_code == 400
        assert request_approval(world, token, expires_in_seconds=59).status_code == 400
        assert request_approval(world, token, expires_in_seconds=604801).status_code == 400
        assert request_approval(world, token, risk_category="harmless").status_code == 400
        # The bare tool name is accepted as well as "<server>/<tool>".
        assert request_approval(world, token, tool="create_ticket").status_code == 201
        assert AuditEvent.objects.filter(action="approval.requested").count() == 1

    def test_caller_authorization(self, world: World, login: Any) -> None:
        # Members without tool:execute_write in the workspace are refused (and the denial is audited).
        denied = request_approval(world, world.viewer.access)
        assert denied.status_code == 403
        assert AuditEvent.objects.filter(action="authorization.denied").exists()
        # Outsiders cannot address the workspace.
        assert request_approval(world, world.outsider.access).status_code == 404
        invalid = request_approval(world, "not-a-token")
        assert invalid.status_code == 401
        # Only approval services may create; only readers may read.
        refused = world.gateway.post(
            "/internal/v1/approvals", approval_body(world, world.developer.access), format="json"
        )
        assert refused.status_code == 403
        assert refused.json()["code"] == "service_not_allowed"
        approval = created(world)
        assert world.gateway.get(f"/internal/v1/approvals/{approval['id']}").status_code == 403
        assert APIClient().get(f"/internal/v1/approvals/{approval['id']}").status_code == 403
        assert world.hub.get(f"/internal/v1/approvals/{uuid.uuid4()}").status_code == 404

    def test_delegated_and_api_key_requesters(self, world: World) -> None:
        token = delegation_token(world, world.developer, ["tool:execute_write", "model:invoke"])
        approval = created(world, token)
        assert approval["requested_by"]["id"] == str(world.developer.user.pk)
        # A delegation without tool:execute_write cannot request approvals, nor outside its workspace.
        narrow = delegation_token(world, world.developer, ["model:invoke"])
        assert request_approval(world, narrow).status_code == 403
        other = Workspace.objects.create(
            organization=world.organization, name="Other", slug="other"
        )
        assert request_approval(world, token, workspace=other).status_code == 404

        key = api_key(world.developer, world.organization, ["tool:execute_write"])
        by_key = created(world, key)
        stored = ApprovalRequest.objects.get(pk=by_key["id"])
        assert stored.requested_by_api_key is not None
        assert stored.requested_by_user_id == world.developer.user.pk


class TestPublicReads:
    def test_list_is_limited_to_workspaces_with_approval_read(
        self, world: World, make_user: Any, add_member: Any, login: Any
    ) -> None:
        first = created(world)
        created(world, risk_category="destructive")
        listed = world.reviewer.client.get(world.base).json()
        assert listed["count"] == 2
        assert {item["id"] for item in listed["results"]} >= {first["id"]}
        assert "decisions" not in listed["results"][0]
        # Viewers have no approval:read: they see nothing (but are not refused).
        assert world.viewer.client.get(world.base).json()["count"] == 0
        # Workspace-scoped approval:read only reveals that workspace.
        restricted = Workspace.objects.create(
            organization=world.organization, name="Vault", slug="vault"
        )
        created(world, workspace=restricted)
        auditor = make_user(email="auditor@acme.example")
        add_member(
            world.organization, auditor, admin=world.admin.user, roles=[("auditor", restricted)]
        )
        scoped = login(auditor).client.get(world.base).json()
        assert scoped["count"] == 1
        assert scoped["results"][0]["workspace_id"] == str(restricted.pk)

    def test_filters(self, world: World) -> None:
        approval = created(world)
        created(world)
        client = world.reviewer.client
        assert (
            client.get(f"{world.base}?execution_id={approval['execution_id']}").json()["count"] == 1
        )
        assert client.get(f"{world.base}?status=approved").json()["count"] == 0
        assert client.get(f"{world.base}?status=pending").json()["count"] == 2
        assert client.get(f"{world.base}?workspace_id={world.workspace.pk}").json()["count"] == 2
        assert client.get(f"{world.base}?status=bogus").status_code == 400
        assert client.get(f"{world.base}?workspace_id=nope").status_code == 400

    def test_detail_and_can_decide(self, world: World) -> None:
        approval = created(world)
        url = f"{world.base}/{approval['id']}"
        reviewer_view = world.reviewer.client.get(url).json()
        assert reviewer_view["can_decide"] is True
        assert [d["decision"] for d in reviewer_view["decisions"]] == ["requested"]
        assert reviewer_view["decisions"][0]["actor"]["type"] == "user"
        # The requester cannot decide (separation of duties and no approval:approve).
        assert world.developer.client.get(url).json()["can_decide"] is False
        assert world.viewer.client.get(url).status_code == 403
        assert world.outsider.client.get(url).status_code == 404
        assert world.reviewer.client.get(f"{world.base}/{uuid.uuid4()}").status_code == 404

    def test_requests_in_unreachable_workspaces_do_not_exist_for_members(
        self, world: World, make_user: Any, add_member: Any, login: Any
    ) -> None:
        vault = Workspace.objects.create(
            organization=world.organization, name="Vault", slug="vault"
        )
        hidden = created(world, workspace=vault)
        member = make_user()
        add_member(
            world.organization,
            member,
            admin=world.admin.user,
            roles=[("security_reviewer", world.workspace)],
        )
        client = login(member).client
        assert client.get(f"{world.base}/{hidden['id']}").status_code == 404
        assert (
            client.post(f"{world.base}/{hidden['id']}/approve", {}, format="json").status_code
            == 404
        )
        assert client.get(world.base).json()["count"] == 0


class TestDecisions:
    def test_approve_then_consume_once(self, world: World) -> None:
        approval = created(world)
        response = decide(world.reviewer, world, approval, "approve", comment="Looks right.")
        assert response.status_code == 200, response.content
        body = response.json()
        assert body["status"] == "approved"
        assert body["decided_by"]["id"] == str(world.reviewer.user.pk)
        assert body["decision_comment"] == "Looks right."
        assert body["can_decide"] is False
        assert [d["decision"] for d in body["decisions"]] == ["requested", "approve"]
        assert AuditEvent.objects.filter(action="approval.approved").count() == 1

        used = consume(world, approval, world.developer.access)
        assert used.status_code == 200, used.content
        assert used.json()["consumed_at"] is not None
        stored = ApprovalRequest.objects.get(pk=approval["id"])
        assert stored.consumed_by_service == "mcp-hub"
        assert list(stored.decisions.values_list("decision", flat=True)) == [
            "requested",
            "approve",
            "consume",
        ]
        assert AuditEvent.objects.filter(action="approval.consumed").count() == 1
        # Replay: an approval is single-use.
        replay = consume(world, approval, world.developer.access)
        assert replay.status_code == 409
        assert replay.json()["code"] == "approval_already_used"
        assert replay.json()["decision_comment"] == "Looks right."

    def test_separation_of_duties(
        self, world: World, make_user: Any, add_member: Any, login: Any
    ) -> None:
        # The administrator may approve in general but not their own request.
        approval = created(world, world.admin.access)
        refused = decide(world.admin, world, approval, "approve")
        assert refused.status_code == 403
        assert refused.json()["code"] == "separation_of_duties"
        assert (
            world.admin.client.get(f"{world.base}/{approval['id']}").json()["can_decide"] is False
        )
        assert decide(world.reviewer, world, approval, "approve").status_code == 200

        # Separation of duties is fixed when the request is created; where it is off, the requester may
        # decide (no API turns it off today; this documents the rule).
        template = ApprovalRequest.objects.get(pk=approval["id"])
        relaxed = ApprovalRequest.objects.create(
            organization=template.organization,
            workspace=template.workspace,
            action=template.action,
            action_hash=template.action_hash,
            tool=template.tool,
            arguments=template.arguments,
            risk_category=template.risk_category,
            requested_by_user=world.admin.user,
            requesting_service="mcp-hub",
            separation_of_duties=False,
            idempotency_key="relaxed",
            expires_at=template.expires_at,
        )
        assert decide(world.admin, world, {"id": relaxed.pk}, "approve").status_code == 200

    def test_decisions_are_human_only(self, world: World) -> None:
        approval = created(world)
        key = api_key(world.reviewer, world.organization, ["approval:read", "workspace:read"])
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {key}")
        assert client.get(f"{world.base}/{approval['id']}").json()["can_decide"] is False
        for verb in ("approve", "reject", "request-changes", "cancel"):
            response = client.post(
                f"{world.base}/{approval['id']}/{verb}", {"comment": "x"}, format="json"
            )
            assert response.status_code == 403, verb
            assert response.json()["code"] == "human_decision_required"
        # Delegation tokens are never accepted by public APIs.
        token = delegation_token(world, world.admin, ["approval:read"])
        delegated = APIClient()
        delegated.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        assert (
            delegated.post(f"{world.base}/{approval['id']}/approve", {}, format="json").status_code
            == 401
        )
        assert ApprovalRequest.objects.get(pk=approval["id"]).status == "pending"

    def test_approver_permission_is_required(self, world: World) -> None:
        approval = created(world, world.admin.access)
        for session in (world.developer, world.operator):
            response = decide(session, world, approval, "approve")
            assert response.status_code == 403
            assert response.json()["code"] == "permission_denied"
        assert decide(world.viewer, world, approval, "approve").status_code == 403
        assert decide(world.outsider, world, approval, "approve").status_code == 404

    def test_reject_and_request_changes_need_a_comment_and_block_consumption(
        self, world: World
    ) -> None:
        rejected = created(world)
        missing = decide(world.reviewer, world, rejected, "reject")
        assert missing.status_code == 400
        blank = decide(world.reviewer, world, rejected, "reject", comment="   ")
        assert blank.status_code == 400
        assert (
            decide(world.reviewer, world, rejected, "reject", comment="Wrong queue.").json()[
                "status"
            ]
            == "rejected"
        )
        refused = consume(world, rejected, world.developer.access)
        assert refused.status_code == 409
        assert refused.json()["code"] == "approval_rejected"
        assert refused.json()["decision_comment"] == "Wrong queue."

        changes = created(world)
        response = decide(
            world.reviewer, world, changes, "request-changes", comment="Use priority low."
        )
        assert response.json()["status"] == "changes_requested"
        blocked = consume(world, changes, world.developer.access)
        assert blocked.json()["code"] == "approval_changes_requested"
        assert blocked.json()["decision_comment"] == "Use priority low."
        # Only pending requests can change.
        again = decide(world.reviewer, world, changes, "approve")
        assert again.status_code == 409
        assert again.json()["code"] == "invalid_transition"
        assert again.json()["approval_status"] == "changes_requested"
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        assert {"approval.rejected", "approval.changes_requested"} <= actions

    def test_cancellation_by_requester_or_approver(self, world: World) -> None:
        own = created(world)
        assert decide(world.operator, world, own, "cancel").status_code == 403
        cancelled = decide(world.developer, world, own, "cancel", reason="No longer needed.")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["decided_by"]["id"] == str(world.developer.user.pk)
        assert decide(world.developer, world, own, "cancel").status_code == 409
        blocked = consume(world, own, world.developer.access)
        assert blocked.json()["code"] == "approval_cancelled"
        assert blocked.json()["decision_comment"] == "No longer needed."

        by_approver = created(world)
        assert decide(world.reviewer, world, by_approver, "cancel").json()["status"] == "cancelled"
        assert AuditEvent.objects.filter(action="approval.cancelled").count() == 2


class TestConsume:
    def test_consumption_is_bound_to_hash_and_requester(self, world: World) -> None:
        approval = created(world)
        pending = consume(world, approval, world.developer.access)
        assert pending.status_code == 409
        assert pending.json()["code"] == "approval_pending"
        decide(world.reviewer, world, approval, "approve")

        modified = action_hash(
            make_action(world.organization, world.workspace, {**ARGUMENTS, "priority": "low"})
        )
        mismatch = consume(world, approval, world.developer.access, modified)
        assert mismatch.status_code == 409
        assert mismatch.json()["code"] == "approval_mismatch"
        wrong_requester = consume(world, approval, world.reviewer.access)
        assert wrong_requester.json()["code"] == "approval_mismatch"
        assert "decision_comment" not in wrong_requester.json()
        assert consume(world, approval, world.outsider.access).json()["code"] == "approval_mismatch"
        # Only approval services may consume.
        refused = world.gateway.post(
            f"/internal/v1/approvals/{approval['id']}/consume",
            {"token": world.developer.access, "action_hash": approval["action_hash"]},
            format="json",
        )
        assert refused.status_code == 403
        missing = world.hub.post(
            f"/internal/v1/approvals/{uuid.uuid4()}/consume",
            {"token": world.developer.access, "action_hash": approval["action_hash"]},
            format="json",
        )
        assert missing.status_code == 404
        assert ApprovalRequest.objects.get(pk=approval["id"]).consumed_at is None

    def test_a_delegation_of_the_requester_may_consume(self, world: World) -> None:
        approval = created(world)
        decide(world.reviewer, world, approval, "approve")
        token = delegation_token(world, world.developer, ["tool:execute_write"])
        assert consume(world, approval, token).status_code == 200

    def test_consumer_needs_tool_execute_write(self, world: World) -> None:
        approval = created(world)
        decide(world.reviewer, world, approval, "approve")
        token = delegation_token(world, world.developer, ["model:invoke"])
        response = consume(world, approval, token)
        assert response.status_code == 403
        assert ApprovalRequest.objects.get(pk=approval["id"]).consumed_at is None


class TestExpiry:
    def test_lazy_expiry_on_read(self, world: World, clock: Clock) -> None:
        approval = created(world, expires_in_seconds=60)
        clock.advance(seconds=61)
        read = world.agents.get(f"/internal/v1/approvals/{approval['id']}").json()
        assert read["status"] == "expired"
        assert read["decided_by"] == {"type": "system", "id": "", "label": "system"}
        assert AuditEvent.objects.filter(action="approval.expired").count() == 1
        refused = decide(world.reviewer, world, approval, "approve")
        assert refused.status_code == 409
        assert refused.json()["approval_status"] == "expired"
        assert consume(world, approval, world.developer.access).json()["code"] == "approval_expired"
        decisions = ApprovalDecision.objects.filter(request_id=approval["id"])
        assert sorted(decisions.values_list("decision", flat=True)) == ["expire", "requested"]

    def test_lazy_expiry_on_public_reads_and_actions(self, world: World, clock: Clock) -> None:
        listed = created(world, expires_in_seconds=60)
        detailed = created(world, expires_in_seconds=60)
        acted = created(world, expires_in_seconds=60)
        consumed = created(world, expires_in_seconds=60)
        clock.advance(seconds=61)
        page = world.reviewer.client.get(f"{world.base}?status=expired").json()
        assert {item["id"] for item in page["results"]} == {
            listed["id"],
            detailed["id"],
            acted["id"],
            consumed["id"],
        }

        fresh = created(world, expires_in_seconds=60)
        clock.advance(seconds=61)
        assert (
            world.reviewer.client.get(f"{world.base}/{fresh['id']}").json()["status"] == "expired"
        )
        other = created(world, expires_in_seconds=60)
        clock.advance(seconds=61)
        assert decide(world.developer, world, other, "cancel").status_code == 409

    def test_approved_requests_expire_for_consumption(self, world: World, clock: Clock) -> None:
        approval = created(world, expires_in_seconds=60)
        decide(world.reviewer, world, approval, "approve")
        clock.advance(seconds=61)
        response = consume(world, approval, world.developer.access)
        assert response.status_code == 409
        assert response.json()["code"] == "approval_expired"
        assert ApprovalRequest.objects.get(pk=approval["id"]).status == "approved"

    def test_expire_command(
        self, world: World, clock: Clock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        due = created(world, expires_in_seconds=60)
        later = created(world, expires_in_seconds=3600)
        clock.advance(seconds=61)
        call_command("expire_approvals")
        assert "Expired 1 approval request(s)." in capsys.readouterr().out
        assert ApprovalRequest.objects.get(pk=due["id"]).status == "expired"
        assert ApprovalRequest.objects.get(pk=later["id"]).status == "pending"


class TestServiceCancellation:
    def test_readers_cancel_pending_requests(self, world: World) -> None:
        approval = created(world)
        url = f"/internal/v1/approvals/{approval['id']}/cancel"
        assert world.agents.post(url, {}, format="json").status_code == 400
        assert world.gateway.post(url, {"reason": "x"}, format="json").status_code == 403
        response = world.agents.post(url, {"reason": "Execution cancelled."}, format="json")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "cancelled"
        assert body["decided_by"] == {
            "type": "service",
            "id": "agent-engine",
            "label": "agent-engine",
        }
        assert body["decision_comment"] == "Execution cancelled."
        event = AuditEvent.objects.get(action="approval.cancelled")
        assert event.actor_type == "service"
        again = world.agents.post(url, {"reason": "again"}, format="json")
        assert again.status_code == 409
        assert again.json()["code"] == "invalid_transition"


class TestImmutability:
    def _approved(self, world: World) -> dict[str, Any]:
        approval = created(world)
        decide(world.reviewer, world, approval, "approve")
        return approval

    def _refused(self, statement: str, params: list[Any]) -> None:
        with (
            pytest.raises(ProgrammingError, match=r"immutable|append-only"),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(statement, params)

    @pytest.mark.parametrize(
        "assignment",
        [
            'arguments = \'{"title": "other"}\'::jsonb',
            "action = '{}'::jsonb",
            "action_hash = repeat('0', 64)",
            "tool = 'service-desk/delete_ticket'",
            "target_resource = 'elsewhere'",
            "expected_effects = 'none'",
            "risk_category = 'read_only'",
            "evidence = 'forged'",
            "execution_id = NULL",
            "agent_key = 'other'",
            "requested_by_user_id = NULL",
            "requesting_service = 'agent-engine'",
            "required_permission = 'approval:read'",
            "separation_of_duties = false",
            "idempotency_key = 'other'",
            "expires_at = expires_at + interval '1 day'",
            "created_at = now()",
        ],
    )
    def test_payload_columns_cannot_change(self, world: World, assignment: str) -> None:
        approval = created(world)
        self._refused(
            f"UPDATE approvals_approvalrequest SET {assignment} WHERE id = %s",  # noqa: S608
            [approval["id"]],
        )

    def test_requests_and_decisions_cannot_be_deleted_or_rewritten(self, world: World) -> None:
        approval = self._approved(world)
        self._refused("DELETE FROM approvals_approvalrequest WHERE id = %s", [approval["id"]])
        self._refused(
            "UPDATE approvals_approvaldecision SET comment = 'forged' WHERE request_id = %s",
            [approval["id"]],
        )
        self._refused(
            "DELETE FROM approvals_approvaldecision WHERE request_id = %s", [approval["id"]]
        )

    def test_status_transitions_and_single_consumption(self, world: World) -> None:
        approval = self._approved(world)
        for target in ("pending", "rejected"):
            self._refused(
                "UPDATE approvals_approvalrequest SET status = %s WHERE id = %s",
                [target, approval["id"]],
            )
        self._refused(
            "UPDATE approvals_approvalrequest SET decision_comment = 'edited' WHERE id = %s",
            [approval["id"]],
        )
        pending = created(world)
        self._refused(
            "UPDATE approvals_approvalrequest SET consumed_at = clock_timestamp() WHERE id = %s",
            [pending["id"]],
        )
        self._refused(
            "UPDATE approvals_approvalrequest SET status = 'unknown' WHERE id = %s", [pending["id"]]
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE approvals_approvalrequest SET consumed_at = now(), "
                "consumed_by_service = 'mcp-hub' WHERE id = %s",
                [approval["id"]],
            )
        self._refused(
            "UPDATE approvals_approvalrequest SET consumed_at = clock_timestamp() WHERE id = %s",
            [approval["id"]],
        )
        self._refused(
            "UPDATE approvals_approvalrequest SET consumed_at = NULL WHERE id = %s",
            [approval["id"]],
        )

    def test_new_requests_must_start_pending(self, world: World) -> None:
        approval = created(world)
        self._refused(
            "INSERT INTO approvals_approvalrequest (id, organization_id, workspace_id, status, "
            "action, action_hash, tool, target_resource, arguments, expected_effects, "
            "risk_category, evidence, requested_by_user_id, requesting_service, "
            "required_permission, separation_of_duties, idempotency_key, expires_at, created_at, "
            "decision_comment, consumed_by_service) "
            "SELECT gen_random_uuid(), organization_id, workspace_id, 'approved', action, "
            "action_hash, tool, target_resource, arguments, expected_effects, risk_category, "
            "evidence, requested_by_user_id, requesting_service, required_permission, "
            "separation_of_duties, 'forged', expires_at, created_at, '', '' "
            "FROM approvals_approvalrequest WHERE id = %s",
            [approval["id"]],
        )

    def test_orm_guards(self, world: World) -> None:
        approval = created(world)
        stored = ApprovalRequest.objects.get(pk=approval["id"])
        decision = stored.decisions.get()
        with pytest.raises(ImmutableApprovalError):
            stored.delete()
        with pytest.raises(ImmutableApprovalError):
            ApprovalRequest.objects.filter(pk=stored.pk).delete()
        decision.comment = "forged"
        with pytest.raises(ImmutableApprovalError):
            decision.save()
        with pytest.raises(ImmutableApprovalError):
            decision.delete()
        with pytest.raises(ImmutableApprovalError):
            ApprovalDecision.objects.filter(pk=decision.pk).update(comment="forged")
        with pytest.raises(ImmutableApprovalError):
            ApprovalDecision.objects.filter(pk=decision.pk).delete()


@pytest.mark.concurrency
@pytest.mark.django_db(transaction=True)
def test_concurrent_consumption_succeeds_exactly_once(
    make_user: Any, make_org: Any, add_member: Any
) -> None:
    """Two consumers race for the same approval; the row lock lets exactly one use it."""
    requester, reviewer = make_user(), make_user()
    organization = make_org(requester)
    add_member(organization, reviewer, admin=requester, roles=[("security_reviewer", None)])
    approval = create_approval(organization, default_workspace(organization), requester)
    services.decide_approval(
        approval=approval,
        user=reviewer,
        permissions=frozenset({"approval:approve"}),
        decision=DecisionKind.APPROVE,
        comment="",
    )
    identity = services.Requester(
        principal=requester, api_key=None, actor=Actor.for_user(requester)
    )
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def use() -> None:
        try:
            barrier.wait(timeout=10)
            services.consume_approval(
                approval=approval,
                requester=identity,
                permissions=frozenset({"tool:execute_write"}),
                presented_hash=approval.action_hash,
                service="mcp-hub",
            )
            outcomes.append("consumed")
        except services.ApprovalStateError as exc:
            outcomes.append(str(exc.get_codes()))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=use) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["approval_already_used", "consumed"]
    assert ApprovalDecision.objects.filter(request=approval, decision="consume").count() == 1


@pytest.mark.concurrency
@pytest.mark.django_db(transaction=True)
def test_concurrent_creation_with_one_idempotency_key_yields_one_request(
    make_user: Any, make_org: Any
) -> None:
    requester = make_user()
    organization = make_org(requester)
    workspace = default_workspace(organization)
    barrier = threading.Barrier(2)
    results: list[uuid.UUID] = []

    def submit() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(
                create_approval(organization, workspace, requester, idempotency_key="same").pk
            )
        finally:
            connections.close_all()

    threads = [threading.Thread(target=submit) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(results) == 2
    assert len(set(results)) == 1
    assert ApprovalRequest.objects.count() == 1
