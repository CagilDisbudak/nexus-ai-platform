"""Role catalog, escalation prevention, last-administrator protection, and platform administration."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connections

from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.common.exceptions import LastAdministratorError
from nexus_control.iam.catalog import PERMISSIONS, ROLES
from nexus_control.iam.models import Permission, Role, RoleAssignment
from nexus_control.iam.services import delete_role_assignment
from nexus_control.tenancy.models import Organization, OrganizationMembership
from tests.helpers import default_workspace


@pytest.mark.django_db
class TestCatalog:
    def test_catalog_is_synchronized_to_the_database(self) -> None:
        assert set(Permission.objects.values_list("code", flat=True)) == {
            p.code for p in PERMISSIONS
        }
        for definition in ROLES:
            role = Role.objects.get(key=definition.key, organization__isnull=True)
            assert set(role.permissions.values_list("code", flat=True)) == definition.permissions
            assert role.is_system

    def test_roles_endpoint_lists_system_roles(self, login: Any, make_user: Any) -> None:
        roles = login(make_user()).client.get("/api/v1/roles").json()
        assert {role["key"] for role in roles} == {r.key for r in ROLES}
        viewer = next(role for role in roles if role["key"] == "viewer")
        assert "audit:read" not in viewer["permissions"]

    def test_permissions_endpoint(self, login: Any, make_user: Any) -> None:
        permissions = login(make_user()).client.get("/api/v1/permissions").json()
        member_manage = next(p for p in permissions if p["code"] == "member:manage")
        assert member_manage["scope_level"] == "organization"
        assert member_manage["grantable_to_api_keys"] is False


@pytest.mark.django_db
class TestEscalationPrevention:
    def _custom_member_manager(self, organization: Organization) -> Role:
        role = Role.objects.create(
            organization=organization,
            key="people_ops",
            name="People Ops",
            scope_level="organization",
        )
        role.permissions.set(
            Permission.objects.filter(
                code__in=["member:read", "member:manage", "organization:read"]
            )
        )
        return role

    def test_cannot_grant_roles_with_permissions_one_does_not_hold(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin, people_ops, target = make_user(), make_user(), make_user()
        organization = make_org(admin)
        role = self._custom_member_manager(organization)
        for user in (people_ops, target):
            OrganizationMembership.objects.create(organization=organization, user=user)
        RoleAssignment.objects.create(
            scope_type="organization", organization=organization, role=role, user=people_ops
        )
        client = login(people_ops).client
        url = f"/api/v1/organizations/{organization.pk}/role-assignments"

        escalate = client.post(url, {"user_id": str(target.pk), "role": "org_admin"}, format="json")
        assert escalate.status_code == 403
        assert "cannot grant" in escalate.json()["detail"]
        self_escalate = client.post(
            url, {"user_id": str(people_ops.pk), "role": "auditor"}, format="json"
        )
        assert self_escalate.status_code == 403

        allowed = client.post(url, {"user_id": str(target.pk), "role": "people_ops"}, format="json")
        assert allowed.status_code == 201

    def test_cannot_revoke_roles_beyond_own_permissions(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin, people_ops = make_user(), make_user()
        organization = make_org(admin)
        role = self._custom_member_manager(organization)
        OrganizationMembership.objects.create(organization=organization, user=people_ops)
        RoleAssignment.objects.create(
            scope_type="organization", organization=organization, role=role, user=people_ops
        )
        admin_assignment = RoleAssignment.objects.get(user=admin, role__key="org_admin")
        response = login(people_ops).client.delete(
            f"/api/v1/organizations/{organization.pk}/role-assignments/{admin_assignment.pk}"
        )
        assert response.status_code == 403
        assert RoleAssignment.objects.filter(pk=admin_assignment.pk).exists()

    def test_assignment_lifecycle_and_duplicates(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, dev, admin=admin, roles=[("viewer", None)])
        client = login(admin).client
        url = f"/api/v1/organizations/{organization.pk}/role-assignments"
        workspace = default_workspace(organization)

        created = client.post(
            url,
            {"user_id": str(dev.pk), "role": "developer", "workspace_id": str(workspace.pk)},
            format="json",
        )
        assert created.status_code == 201
        assert created.json()["workspace"]["slug"] == "default"
        duplicate = client.post(
            url,
            {"user_id": str(dev.pk), "role": "developer", "workspace_id": str(workspace.pk)},
            format="json",
        )
        assert duplicate.status_code == 409
        listed = client.get(f"{url}?user_id={dev.pk}").json()
        assert listed["count"] == 2
        assert client.get(f"{url}?user_id=not-a-uuid").status_code == 400
        removed = client.delete(f"{url}/{created.json()['id']}")
        assert removed.status_code == 204

    def test_non_member_cannot_receive_roles(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin, outsider = make_user(), make_user()
        organization = make_org(admin)
        response = login(admin).client.post(
            f"/api/v1/organizations/{organization.pk}/role-assignments",
            {"user_id": str(outsider.pk), "role": "viewer"},
            format="json",
        )
        assert response.status_code == 400


@pytest.mark.django_db
class TestLastAdministrator:
    def test_last_admin_assignment_cannot_be_deleted(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        assignment = RoleAssignment.objects.get(user=admin, role__key="org_admin")
        response = login(admin).client.delete(
            f"/api/v1/organizations/{organization.pk}/role-assignments/{assignment.pk}"
        )
        assert response.status_code == 409
        assert response.json()["code"] == "last_admin"

    def test_admin_can_step_down_when_another_admin_exists(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        first, second = make_user(), make_user()
        organization = make_org(first)
        add_member(organization, second, admin=first, roles=[("org_admin", None)])
        assignment = RoleAssignment.objects.get(user=first, role__key="org_admin")
        response = login(first).client.delete(
            f"/api/v1/organizations/{organization.pk}/role-assignments/{assignment.pk}"
        )
        assert response.status_code == 204


class _Request:
    def __init__(self, user: User) -> None:
        self.user = user
        self.auth = None


@pytest.mark.concurrency
@pytest.mark.django_db(transaction=True)
def test_concurrent_admin_removals_keep_one_administrator(
    make_user: Any, make_org: Any, add_member: Any
) -> None:
    """Two administrators remove each other at the same time; the row lock lets exactly one succeed."""
    first, second = make_user(), make_user()
    organization = make_org(first)
    add_member(organization, second, admin=first, roles=[("org_admin", None)])
    assignment_of = {
        user.pk: RoleAssignment.objects.select_related("role", "workspace").get(
            user=user, role__key="org_admin"
        )
        for user in (first, second)
    }
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def remove(actor: User, target: User) -> None:
        try:
            barrier.wait(timeout=10)
            delete_role_assignment(
                request=_Request(actor),
                actor=Actor.for_user(actor),
                organization=organization,
                assignment=assignment_of[target.pk],
            )
            outcomes.append("removed")
        except LastAdministratorError:
            outcomes.append("last_admin")
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=remove, args=(first, second)),
        threading.Thread(target=remove, args=(second, first)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["last_admin", "removed"]
    assert (
        RoleAssignment.objects.filter(organization=organization, role__key="org_admin").count() == 1
    )


@pytest.mark.django_db
class TestPlatformAdministration:
    def test_platform_admin_lists_organizations_without_tenant_access(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        operator, customer = make_user(email="ops@example.com"), make_user()
        organization = make_org(customer, name="Customer Inc")
        call_command("create_platform_admin", "--email", "ops@example.com")
        client = login(operator).client

        listed = client.get("/api/v1/platform/organizations").json()
        assert [org["name"] for org in listed["results"]] == ["Customer Inc"]
        assert listed["results"][0]["member_count"] == 1
        assert client.get("/api/v1/users/me").json()["is_platform_admin"] is True
        # Platform administration does not imply access to tenant data.
        assert client.get(f"/api/v1/organizations/{organization.pk}").status_code == 404

    def test_regular_users_cannot_use_platform_endpoints(self, login: Any, make_user: Any) -> None:
        assert login(make_user()).client.get("/api/v1/platform/organizations").status_code == 403
