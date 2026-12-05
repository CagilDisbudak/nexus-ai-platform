"""Organizations, workspaces, and members."""

from __future__ import annotations

from typing import Any

import pytest

from nexus_control.audit.models import AuditEvent
from nexus_control.iam.catalog import ROLES_BY_KEY
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace
from tests.helpers import assignments_of, default_workspace

pytestmark = pytest.mark.django_db


class TestOrganizations:
    def test_create_provisions_default_workspace_and_admin(
        self, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())

        response = session.client.post(
            "/api/v1/organizations", {"name": "Acme Corp"}, format="json"
        )

        assert response.status_code == 201
        body = response.json()
        assert body["slug"] == "acme-corp"
        assert body["member_count"] == 1
        assert body["workspace_count"] == 1
        assert set(body["my_permissions"]) == set(ROLES_BY_KEY["org_admin"].permissions)
        assert [role["role"] for role in body["my_roles"]] == ["org_admin"]
        organization = Organization.objects.get(pk=body["id"])
        workspace = default_workspace(organization)
        assert workspace.slug == "default"
        assert workspace.data_classification == "internal"
        assert assignments_of(session.user, organization) == [("org_admin", "organization")]
        actions = list(
            AuditEvent.objects.filter(organization_id=organization.pk).values_list(
                "action", flat=True
            )
        )
        assert sorted(actions) == [
            "organization.created",
            "role_assignment.created",
            "workspace.created",
        ]

    def test_slug_is_derived_uniquely_and_explicit_conflicts_fail(
        self, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())
        first = session.client.post(
            "/api/v1/organizations", {"name": "Acme Corp"}, format="json"
        ).json()
        second = session.client.post(
            "/api/v1/organizations", {"name": "Acme Corp"}, format="json"
        ).json()
        assert first["slug"] == "acme-corp"
        assert second["slug"].startswith("acme-corp-")
        assert second["slug"] != first["slug"]

        conflict = session.client.post(
            "/api/v1/organizations", {"name": "Other", "slug": "acme-corp"}, format="json"
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "slug_taken"

    def test_invalid_slug_is_rejected(self, login: Any, make_user: Any) -> None:
        session = login(make_user())
        response = session.client.post(
            "/api/v1/organizations", {"name": "Acme", "slug": "-Bad_Slug-"}, format="json"
        )
        assert response.status_code == 400
        assert response.json()["errors"][0]["field"] == "slug"

    def test_list_contains_only_member_organizations(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        alice, bob = make_user(), make_user()
        make_org(alice, name="Alice Org")
        make_org(bob, name="Bob Org")
        names = [org["name"] for org in login(alice).client.get("/api/v1/organizations").json()]
        assert names == ["Alice Org"]

    def test_update_requires_organization_update(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, developer = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, developer, admin=admin, roles=[("developer", None)])
        url = f"/api/v1/organizations/{organization.pk}"

        denied = login(developer).client.patch(url, {"name": "Renamed"}, format="json")
        assert denied.status_code == 403
        assert denied.json()["detail"] == "Missing permission: organization:update."
        assert AuditEvent.objects.filter(action="authorization.denied", outcome="denied").exists()

        allowed = login(admin).client.patch(url, {"name": "Renamed"}, format="json")
        assert allowed.status_code == 200
        assert allowed.json()["name"] == "Renamed"
        event = AuditEvent.objects.get(action="organization.updated")
        assert event.metadata == {"changed": {"name": "Renamed"}}


class TestMembers:
    def test_add_member_with_roles(self, login: Any, make_user: Any, make_org: Any) -> None:
        admin, _newcomer = (
            make_user(),
            make_user(email="new@example.com", display_name="New Person"),
        )
        organization = make_org(admin)
        workspace = default_workspace(organization)

        response = login(admin).client.post(
            f"/api/v1/organizations/{organization.pk}/members",
            {
                "email": "NEW@example.com",
                "role_assignments": [
                    {"role": "auditor"},
                    {"role": "developer", "workspace_id": str(workspace.pk)},
                ],
            },
            format="json",
        )

        assert response.status_code == 201
        body = response.json()
        assert body["user"]["email"] == "new@example.com"
        roles = {(item["role"], item["scope_type"]) for item in body["role_assignments"]}
        assert roles == {("auditor", "organization"), ("developer", "workspace")}
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        assert {"member.added", "role_assignment.created"} <= actions

    def test_add_member_validation(self, login: Any, make_user: Any, make_org: Any) -> None:
        admin, existing = make_user(), make_user(email="exists@example.com")
        organization = make_org(admin)
        client = login(admin).client
        url = f"/api/v1/organizations/{organization.pk}/members"

        unknown = client.post(
            url,
            {"email": "ghost@example.com", "role_assignments": [{"role": "viewer"}]},
            format="json",
        )
        assert unknown.status_code == 400
        no_roles = client.post(
            url, {"email": "exists@example.com", "role_assignments": []}, format="json"
        )
        assert no_roles.status_code == 400
        bad_role = client.post(
            url,
            {"email": "exists@example.com", "role_assignments": [{"role": "platform_admin"}]},
            format="json",
        )
        assert bad_role.status_code == 400
        assert (
            client.post(
                url,
                {"email": "exists@example.com", "role_assignments": [{"role": "viewer"}]},
                format="json",
            ).status_code
            == 201
        )
        duplicate = client.post(
            url,
            {"email": "exists@example.com", "role_assignments": [{"role": "viewer"}]},
            format="json",
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "already_member"
        assert OrganizationMembership.objects.filter(user=existing).count() == 1

    def test_member_list_has_constant_query_count(
        self,
        login: Any,
        make_user: Any,
        make_org: Any,
        add_member: Any,
        django_assert_max_num_queries: Any,
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        client = login(admin).client
        url = f"/api/v1/organizations/{organization.pk}/members"
        for _ in range(3):
            add_member(organization, make_user(), admin=admin)
        with django_assert_max_num_queries(12) as small:
            assert client.get(url).status_code == 200
        for _ in range(12):
            add_member(organization, make_user(), admin=admin)
        with django_assert_max_num_queries(len(small.captured_queries)):
            response = client.get(url)
        assert response.json()["count"] == 16

    def test_member_search(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin = make_user(email="admin@example.com")
        organization = make_org(admin)
        add_member(
            organization,
            make_user(email="grace@example.com", display_name="Grace Hopper"),
            admin=admin,
        )
        response = login(admin).client.get(
            f"/api/v1/organizations/{organization.pk}/members?search=hopper"
        )
        assert [m["user"]["email"] for m in response.json()["results"]] == ["grace@example.com"]

    def test_last_admin_cannot_leave_or_be_removed(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        membership = OrganizationMembership.objects.get(user=admin, organization=organization)
        response = login(admin).client.delete(
            f"/api/v1/organizations/{organization.pk}/members/{membership.pk}"
        )
        assert response.status_code == 409
        assert response.json()["code"] == "last_admin"

    def test_members_can_leave_but_not_remove_others(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, alice, bob = make_user(), make_user(), make_user()
        organization = make_org(admin)
        alice_membership = add_member(organization, alice, admin=admin)
        bob_membership = add_member(organization, bob, admin=admin)
        base = f"/api/v1/organizations/{organization.pk}/members"

        assert login(alice).client.delete(f"{base}/{bob_membership.pk}").status_code == 403
        assert login(alice).client.delete(f"{base}/{alice_membership.pk}").status_code == 204
        assert not OrganizationMembership.objects.filter(pk=alice_membership.pk).exists()
        assert assignments_of(alice, organization) == []
        event = AuditEvent.objects.get(action="member.removed")
        assert event.metadata["self_removal"] is True

    def test_admin_removes_member_and_their_api_keys_are_revoked(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev = make_user(), make_user()
        organization = make_org(admin)
        membership = add_member(organization, dev, admin=admin)
        key = (
            login(dev)
            .client.post(
                f"/api/v1/organizations/{organization.pk}/api-keys",
                {"name": "ci", "scopes": ["organization:read"]},
                format="json",
            )
            .json()
        )
        response = login(admin).client.delete(
            f"/api/v1/organizations/{organization.pk}/members/{membership.pk}"
        )
        assert response.status_code == 204
        from nexus_control.iam.models import APIKey

        assert APIKey.objects.get(pk=key["api_key"]["id"]).status == "revoked"


class TestWorkspaces:
    def test_admin_creates_and_updates_workspace(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        client = login(admin).client

        created = client.post(
            f"/api/v1/organizations/{organization.pk}/workspaces",
            {"name": "Payments Team", "data_classification": "confidential"},
            format="json",
        )
        assert created.status_code == 201
        workspace_id = created.json()["id"]
        assert created.json()["slug"] == "payments-team"

        updated = client.patch(
            f"/api/v1/workspaces/{workspace_id}",
            {"data_classification": "restricted"},
            format="json",
        )
        assert updated.status_code == 200
        assert updated.json()["data_classification"] == "restricted"
        assert "workspace:update" in updated.json()["my_permissions"]
        event = AuditEvent.objects.get(action="workspace.updated")
        assert event.metadata["previous"] == {"data_classification": "confidential"}

        listed = client.get(f"/api/v1/organizations/{organization.pk}/workspaces").json()
        assert [w["slug"] for w in listed] == ["default", "payments-team"]

    def test_duplicate_workspace_slug_conflicts(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        response = login(admin).client.post(
            f"/api/v1/organizations/{organization.pk}/workspaces",
            {"name": "Default"},
            format="json",
        )
        assert response.status_code == 409

    def test_workspace_scoped_member_sees_only_assigned_workspaces(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, contractor = make_user(), make_user()
        organization = make_org(admin)
        hidden = default_workspace(organization)
        shared = Workspace.objects.create(organization=organization, name="Shared", slug="shared")
        add_member(organization, contractor, admin=admin, roles=[("developer", shared)])
        client = login(contractor).client

        listed = client.get(f"/api/v1/organizations/{organization.pk}/workspaces").json()
        assert [w["slug"] for w in listed] == ["shared"]
        assert client.get(f"/api/v1/workspaces/{shared.pk}").status_code == 200
        assert client.get(f"/api/v1/workspaces/{hidden.pk}").status_code == 404
        org = client.get(f"/api/v1/organizations/{organization.pk}").json()
        assert set(org["my_permissions"]) == {"organization:read", "role:read"}
        assert client.get(f"/api/v1/organizations/{organization.pk}/members").status_code == 403
        assert (
            client.patch(
                f"/api/v1/workspaces/{shared.pk}", {"name": "Mine"}, format="json"
            ).status_code
            == 403
        )

    def test_org_admin_role_at_workspace_scope_grants_only_workspace_permissions(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, lead = make_user(), make_user()
        organization = make_org(admin)
        team = Workspace.objects.create(organization=organization, name="Team", slug="team")
        add_member(organization, lead, admin=admin, roles=[("org_admin", team)])
        client = login(lead).client
        assert (
            client.patch(
                f"/api/v1/workspaces/{team.pk}", {"name": "Team A"}, format="json"
            ).status_code
            == 200
        )
        assert (
            client.get(f"/api/v1/organizations/{organization.pk}/audit-events").status_code == 403
        )
        assert (
            client.post(
                f"/api/v1/organizations/{organization.pk}/workspaces",
                {"name": "Another"},
                format="json",
            ).status_code
            == 403
        )

    def test_developer_cannot_create_workspaces(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, dev, admin=admin)
        response = login(dev).client.post(
            f"/api/v1/organizations/{organization.pk}/workspaces", {"name": "Rogue"}, format="json"
        )
        assert response.status_code == 403
