"""Service accounts (IAM-015): lifecycle, roles, keys, authentication, delegation, and limits."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from rest_framework.test import APIClient

from nexus_control.approvals.hashing import action_hash
from nexus_control.approvals.models import DecisionActorType
from nexus_control.audit.models import AuditEvent
from nexus_control.iam.models import APIKey, Permission, Role, RoleAssignment, ServiceAccount
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace
from tests.conftest import Session
from tests.helpers import default_workspace

pytestmark = pytest.mark.django_db


@dataclass
class Setup:
    organization: Organization
    workspace: Workspace
    admin: Session
    internal: dict[str, APIClient]

    @property
    def base(self) -> str:
        return f"/api/v1/organizations/{self.organization.pk}/service-accounts"


@pytest.fixture
def setup(
    make_user: Any, make_org: Any, login: Any, internal_clients: dict[str, APIClient]
) -> Setup:
    admin = make_user(email="admin@acme.example")
    organization = make_org(admin, name="Acme")
    return Setup(
        organization=organization,
        workspace=default_workspace(organization),
        admin=login(admin),
        internal=internal_clients,
    )


def create_account(setup: Setup, name: str = "ci-bot", **extra: Any) -> dict[str, Any]:
    response = setup.admin.client.post(setup.base, {"name": name, **extra}, format="json")
    assert response.status_code == 201, response.content
    return dict(response.json())


def grant(
    setup: Setup, account: dict[str, Any], role: str, workspace: Workspace | None = None
) -> Any:
    body: dict[str, Any] = {"role": role}
    if workspace is not None:
        body["workspace_id"] = str(workspace.pk)
    return setup.admin.client.post(
        f"{setup.base}/{account['id']}/role-assignments", body, format="json"
    )


def create_key(setup: Setup, account: dict[str, Any], scopes: list[str], **extra: Any) -> Any:
    return setup.admin.client.post(
        f"{setup.base}/{account['id']}/api-keys",
        {"name": "deploy", "scopes": scopes, **extra},
        format="json",
    )


def key_client(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def account_with_key(
    setup: Setup, role: str = "developer", scopes: list[str] | None = None
) -> tuple[dict[str, Any], str]:
    account = create_account(setup)
    assert grant(setup, account, role).status_code == 201
    response = create_key(
        setup, account, scopes or ["workspace:read", "model:invoke", "tool:execute_write"]
    )
    assert response.status_code == 201, response.content
    return account, str(response.json()["token"])


class TestLifecycle:
    def test_create_list_update_and_audit(self, setup: Setup) -> None:
        account = create_account(setup, description="Deploys from CI")
        assert account["status"] == "active"
        assert account["organization_id"] == str(setup.organization.pk)
        assert account["created_by"]["email"] == "admin@acme.example"
        assert account["role_assignments"] == []
        duplicate = setup.admin.client.post(setup.base, {"name": "CI-Bot"}, format="json")
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "name_taken"
        assert setup.admin.client.post(setup.base, {"name": "  "}, format="json").status_code == 400

        listed = setup.admin.client.get(setup.base).json()
        assert listed["count"] == 1
        url = f"{setup.base}/{account['id']}"
        assert setup.admin.client.get(url).json()["description"] == "Deploys from CI"
        updated = setup.admin.client.patch(
            url, {"name": "release-bot", "description": "Releases"}, format="json"
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "release-bot"
        unchanged = setup.admin.client.patch(url, {"name": "release-bot"}, format="json")
        assert unchanged.status_code == 200
        create_account(setup, name="other-bot")
        clash = setup.admin.client.patch(url, {"name": "Other-Bot"}, format="json")
        assert clash.status_code == 409
        assert setup.admin.client.get(f"{setup.base}/{uuid.uuid4()}").status_code == 404
        actions = list(
            AuditEvent.objects.filter(resource_type="service_account").values_list(
                "action", flat=True
            )
        )
        assert actions.count("service_account.created") == 2
        assert actions.count("service_account.updated") == 1

    def test_permissions(self, setup: Setup, make_user: Any, add_member: Any, login: Any) -> None:
        account = create_account(setup)
        developer, auditor = make_user(), make_user()
        add_member(setup.organization, developer, admin=setup.admin.user)
        add_member(setup.organization, auditor, admin=setup.admin.user, roles=[("auditor", None)])
        dev_client, auditor_client = login(developer).client, login(auditor).client
        assert dev_client.get(setup.base).status_code == 403
        assert auditor_client.get(setup.base).status_code == 200
        assert auditor_client.get(f"{setup.base}/{account['id']}/api-keys").status_code == 200
        assert auditor_client.post(setup.base, {"name": "x"}, format="json").status_code == 403
        assert (
            auditor_client.post(
                f"{setup.base}/{account['id']}/disable", {}, format="json"
            ).status_code
            == 403
        )

    def test_service_accounts_are_never_members(self, setup: Setup) -> None:
        account, _token = account_with_key(setup)
        assert (
            not OrganizationMembership.objects.filter(organization=setup.organization)
            .exclude(user=setup.admin.user)
            .exists()
        )
        members = setup.admin.client.get(
            f"/api/v1/organizations/{setup.organization.pk}/members"
        ).json()
        assert members["count"] == 1
        # Organization-level role assignment listings show people only.
        listed = setup.admin.client.get(
            f"/api/v1/organizations/{setup.organization.pk}/role-assignments"
        ).json()
        assert all(item["user"] is not None for item in listed["results"])
        sa_assignment = RoleAssignment.objects.get(service_account_id=account["id"])
        assert (
            setup.admin.client.delete(
                f"/api/v1/organizations/{setup.organization.pk}/role-assignments/{sa_assignment.pk}"
            ).status_code
            == 404
        )


class TestRoles:
    def test_assign_list_and_remove(self, setup: Setup) -> None:
        account = create_account(setup)
        created = grant(setup, account, "developer", setup.workspace)
        assert created.status_code == 201
        assert created.json()["workspace"]["id"] == str(setup.workspace.pk)
        assert grant(setup, account, "developer", setup.workspace).status_code == 409
        assert grant(setup, account, "no-such-role").status_code == 400
        url = f"{setup.base}/{account['id']}/role-assignments"
        assert setup.admin.client.get(url).json()["count"] == 1
        detail = setup.admin.client.get(f"{setup.base}/{account['id']}").json()
        assert detail["role_assignments"][0]["role"] == "developer"
        assert setup.admin.client.delete(f"{url}/{created.json()['id']}").status_code == 204
        assert setup.admin.client.delete(f"{url}/{created.json()['id']}").status_code == 404
        event = AuditEvent.objects.filter(action="role_assignment.created").latest("id")
        assert event.metadata["service_account_id"] == account["id"]

    def test_no_escalation(self, setup: Setup, make_user: Any, login: Any) -> None:
        account = create_account(setup)
        role = Role.objects.create(
            organization=setup.organization,
            key="sa_ops",
            name="SA Ops",
            scope_level="organization",
        )
        role.permissions.set(
            Permission.objects.filter(
                code__in=["service_account:read", "service_account:manage", "workspace:read"]
            )
        )
        operator = make_user()
        OrganizationMembership.objects.create(organization=setup.organization, user=operator)
        RoleAssignment.objects.create(
            scope_type="organization", organization=setup.organization, role=role, user=operator
        )
        client = login(operator).client
        url = f"{setup.base}/{account['id']}/role-assignments"
        escalate = client.post(url, {"role": "org_admin"}, format="json")
        assert escalate.status_code == 403
        assert "cannot grant" in escalate.json()["detail"]
        assert client.post(url, {"role": "sa_ops"}, format="json").status_code == 201
        # A developer role held by the account cannot be revoked by someone lacking its permissions.
        held = grant(setup, account, "developer")
        assert client.delete(f"{url}/{held.json()['id']}").status_code == 403
        # Keys: the creator must hold every scope too.
        refused = client.post(
            f"{setup.base}/{account['id']}/api-keys",
            {"name": "k", "scopes": ["model:invoke"]},
            format="json",
        )
        assert refused.status_code == 403


class TestKeys:
    def test_key_rules(self, setup: Setup) -> None:
        account = create_account(setup)
        grant(setup, account, "developer")
        created = create_key(setup, account, ["model:invoke", "workspace:read"])
        assert created.status_code == 201
        assert created["Cache-Control"] == "no-store"
        body = created.json()
        assert body["token"].startswith("nxs_")
        assert body["api_key"]["service_account_id"] == account["id"]
        stored = APIKey.objects.get(pk=body["api_key"]["id"])
        assert stored.owner_id is None
        assert body["token"].split("_", 2)[2] not in stored.secret_hash
        # Scopes the service account does not hold, or that keys can never hold, are refused.
        not_held = create_key(setup, account, ["audit:read"])
        assert not_held.status_code == 400
        assert "does not hold" in not_held.json()["errors"][0]["message"]
        assert create_key(setup, account, ["approval:approve"]).status_code == 400
        assert create_key(setup, account, ["service_account:manage"]).status_code == 400
        workspace_bound = create_key(
            setup, account, ["model:invoke"], workspace_id=str(setup.workspace.pk)
        )
        assert workspace_bound.status_code == 201
        listed = setup.admin.client.get(f"{setup.base}/{account['id']}/api-keys").json()
        assert listed["count"] == 2
        assert "token" not in listed["results"][0]
        # Personal key listings exclude service-account keys.
        personal = setup.admin.client.get(
            f"/api/v1/organizations/{setup.organization.pk}/api-keys"
        ).json()
        assert personal["count"] == 0
        assert (
            setup.admin.client.delete(
                f"/api/v1/organizations/{setup.organization.pk}/api-keys/{body['api_key']['id']}"
            ).status_code
            == 404
        )

    def test_revocation_and_disabled_accounts(self, setup: Setup) -> None:
        account, token = account_with_key(setup)
        client = key_client(token)
        org_url = f"/api/v1/organizations/{setup.organization.pk}"
        assert client.get(org_url).status_code == 200

        disabled = setup.admin.client.post(
            f"{setup.base}/{account['id']}/disable", {}, format="json"
        )
        assert disabled.json()["status"] == "disabled"
        assert client.get(org_url).status_code == 401
        authorize = setup.internal["llm-gateway"].post(
            "/internal/v1/authorize", {"token": token}, format="json"
        )
        assert authorize.status_code == 401
        assert (
            create_key(setup, account, ["model:invoke"]).json()["code"]
            == "service_account_disabled"
        )
        # Disabling twice is idempotent; enabling restores access.
        setup.admin.client.post(f"{setup.base}/{account['id']}/disable", {}, format="json")
        enabled = setup.admin.client.post(f"{setup.base}/{account['id']}/enable", {}, format="json")
        assert enabled.json()["status"] == "active"
        assert client.get(org_url).status_code == 200
        assert AuditEvent.objects.filter(action="service_account.disabled").count() == 1
        assert AuditEvent.objects.filter(action="service_account.enabled").count() == 1

        key_id = APIKey.objects.get(service_account_id=account["id"]).pk
        revoke_url = f"{setup.base}/{account['id']}/api-keys/{key_id}"
        assert setup.admin.client.delete(revoke_url).status_code == 204
        assert client.get(org_url).status_code == 401
        assert (
            setup.admin.client.delete(
                f"{setup.base}/{account['id']}/api-keys/{uuid.uuid4()}"
            ).status_code
            == 404
        )
        event = AuditEvent.objects.get(action="api_key.revoked")
        assert event.metadata["service_account_id"] == account["id"]


class TestAuthentication:
    def test_service_account_keys_act_as_the_account(self, setup: Setup) -> None:
        account, token = account_with_key(setup)
        client = key_client(token)
        organizations = client.get("/api/v1/organizations").json()
        assert [org["id"] for org in organizations] == [str(setup.organization.pk)]
        assert organizations[0]["my_roles"][0]["role"] == "developer"
        detail = client.get(f"/api/v1/organizations/{setup.organization.pk}").json()
        assert "model:invoke" in detail["my_permissions"]
        assert "audit:read" not in detail["my_permissions"]
        workspaces = client.get(f"/api/v1/organizations/{setup.organization.pk}/workspaces").json()
        assert [w["id"] for w in workspaces] == [str(setup.workspace.pk)]
        assert client.get(f"/api/v1/workspaces/{setup.workspace.pk}").status_code == 200
        me = client.get("/api/v1/users/me")
        assert me.status_code == 403
        assert me.json()["code"] == "user_required"
        assert (
            client.get(f"/api/v1/organizations/{setup.organization.pk}/api-keys").json()["count"]
            == 0
        )
        # Audit events name the service account and the key.
        denied = client.get(f"/api/v1/organizations/{setup.organization.pk}/audit-events")
        assert denied.status_code == 403
        event = AuditEvent.objects.filter(action="authorization.denied").latest("id")
        assert event.actor_type == "service_account"
        assert event.actor_id == account["id"]
        assert event.actor_label.startswith("ci-bot (")

    def test_internal_authorize_principal_and_permission_intersection(self, setup: Setup) -> None:
        account, token = account_with_key(setup, scopes=["model:invoke", "workspace:read"])
        gateway = setup.internal["llm-gateway"]
        body = gateway.post(
            "/internal/v1/authorize",
            {"token": token, "workspace_id": str(setup.workspace.pk)},
            format="json",
        ).json()
        assert body["principal"]["type"] == "api_key"
        assert body["principal"]["principal_type"] == "service_account"
        assert body["principal"]["user_id"] == account["id"]
        assert body["principal"]["email"] is None
        assert body["principal"]["label"] == "ci-bot"
        assert body["principal"]["display_name"] == "ci-bot"
        assert set(body["permissions"]) == {
            "model:invoke",
            "workspace:read",
            "organization:read",
            "role:read",
        }
        # Removing the account's role takes effect immediately.
        RoleAssignment.objects.filter(service_account_id=account["id"]).delete()
        reduced = gateway.post(
            "/internal/v1/authorize",
            {"token": token, "organization_id": str(setup.organization.pk)},
            format="json",
        ).json()
        assert set(reduced["permissions"]) == {"organization:read", "role:read"}
        assert (
            gateway.post(
                "/internal/v1/authorize",
                {"token": token, "workspace_id": str(setup.workspace.pk)},
                format="json",
            ).status_code
            == 404
        )

    def test_users_get_principal_type_user(self, setup: Setup) -> None:
        body = (
            setup.internal["llm-gateway"]
            .post("/internal/v1/authorize", {"token": setup.admin.access}, format="json")
            .json()
        )
        assert body["principal"]["principal_type"] == "user"
        assert body["principal"]["label"] == "admin@acme.example"

    def test_other_organizations_are_invisible(
        self, setup: Setup, make_user: Any, make_org: Any
    ) -> None:
        _account, token = account_with_key(setup)
        other = make_org(make_user(), name="Globex")
        client = key_client(token)
        assert client.get(f"/api/v1/organizations/{other.pk}").status_code == 404
        assert (
            setup.internal["llm-gateway"]
            .post(
                "/internal/v1/authorize",
                {"token": token, "workspace_id": str(default_workspace(other).pk)},
                format="json",
            )
            .status_code
            == 404
        )

    def test_workspace_creation_by_a_service_account(self, setup: Setup) -> None:
        account = create_account(setup)
        grant(setup, account, "org_admin")
        token = create_key(setup, account, ["workspace:create"]).json()["token"]
        response = key_client(token).post(
            f"/api/v1/organizations/{setup.organization.pk}/workspaces",
            {"name": "Automation"},
            format="json",
        )
        assert response.status_code == 201
        assert Workspace.objects.get(pk=response.json()["id"]).created_by is None
        event = AuditEvent.objects.get(
            action="workspace.created", workspace_id=response.json()["id"]
        )
        assert event.actor_type == "service_account"

    def test_service_account_org_admins_do_not_count_as_administrators(self, setup: Setup) -> None:
        account = create_account(setup)
        grant(setup, account, "org_admin")
        admin_assignment = RoleAssignment.objects.get(user=setup.admin.user, role__key="org_admin")
        response = setup.admin.client.delete(
            f"/api/v1/organizations/{setup.organization.pk}/role-assignments/{admin_assignment.pk}"
        )
        assert response.status_code == 409
        assert response.json()["code"] == "last_admin"
        assert ServiceAccount.objects.filter(pk=account["id"]).exists()


class TestDelegationAndApprovals:
    def test_service_account_keys_can_be_delegated(self, setup: Setup) -> None:
        account, token = account_with_key(setup)
        agents = setup.internal["agent-engine"]
        issued = agents.post(
            "/internal/v1/delegations",
            {
                "token": token,
                "workspace_id": str(setup.workspace.pk),
                "scopes": ["model:invoke"],
                "ttl_seconds": 600,
            },
            format="json",
        )
        assert issued.status_code == 201, issued.content
        escalated = agents.post(
            "/internal/v1/delegations",
            {
                "token": token,
                "workspace_id": str(setup.workspace.pk),
                "scopes": ["knowledge:query"],  # held by developers, but not granted to the key
                "ttl_seconds": 600,
            },
            format="json",
        )
        assert escalated.status_code == 403
        delegated = issued.json()["token"]
        gateway = setup.internal["llm-gateway"]
        body = gateway.post("/internal/v1/authorize", {"token": delegated}, format="json").json()
        assert body["principal"]["principal_type"] == "service_account"
        assert body["principal"]["user_id"] == account["id"]
        assert body["permissions"] == ["model:invoke"]
        by_org = gateway.post(
            "/internal/v1/authorize",
            {"token": delegated, "organization_id": str(setup.organization.pk)},
            format="json",
        )
        assert by_org.status_code == 200
        assert set(by_org.json()["permissions"]) <= {"model:invoke"}
        assert (
            gateway.post(
                "/internal/v1/authorize",
                {"token": delegated, "organization_id": str(uuid.uuid4())},
                format="json",
            ).status_code
            == 404
        )
        event = AuditEvent.objects.get(action="delegation.issued")
        assert event.actor_type == "service_account"
        setup.admin.client.post(f"{setup.base}/{account['id']}/disable", {}, format="json")
        assert (
            gateway.post("/internal/v1/authorize", {"token": delegated}, format="json").status_code
            == 401
        )

    def test_service_accounts_request_but_never_decide_approvals(self, setup: Setup) -> None:
        account, token = account_with_key(
            setup, scopes=["tool:execute_write", "approval:read", "workspace:read"]
        )
        action = {
            "organization_id": str(setup.organization.pk),
            "workspace_id": str(setup.workspace.pk),
            "server": "service-desk",
            "tool": "close_ticket",
            "arguments": {"ticket": "SD-1"},
        }
        hub = setup.internal["mcp-hub"]
        response = hub.post(
            "/internal/v1/approvals",
            {
                "token": token,
                "workspace_id": str(setup.workspace.pk),
                "idempotency_key": "sa-1",
                "action": action,
                "action_hash": action_hash(action),
                "tool": "service-desk/close_ticket",
                "target_resource": "SD-1",
                "arguments": action["arguments"],
                "expected_effects": "Closes the ticket.",
                "risk_category": "internal_write",
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        approval = response.json()
        assert approval["requested_by"] == {
            "type": DecisionActorType.SERVICE_ACCOUNT.value,
            "id": account["id"],
            "label": "ci-bot",
        }
        assert approval["execution_id"] is None
        assert approval["agent_key"] is None
        base = f"/api/v1/organizations/{setup.organization.pk}/approvals/{approval['id']}"
        refused = key_client(token).post(f"{base}/approve", {}, format="json")
        assert refused.status_code == 403
        assert refused.json()["code"] == "human_decision_required"
        assert setup.admin.client.post(f"{base}/approve", {}, format="json").status_code == 200
        consumed = hub.post(
            f"/internal/v1/approvals/{approval['id']}/consume",
            {"token": token, "action_hash": approval["action_hash"]},
            format="json",
        )
        assert consumed.status_code == 200
        # Another credential, even the administrator's, is not the requester.
        assert (
            hub.post(
                f"/internal/v1/approvals/{approval['id']}/consume",
                {"token": setup.admin.access, "action_hash": approval["action_hash"]},
                format="json",
            ).json()["code"]
            == "approval_mismatch"
        )
