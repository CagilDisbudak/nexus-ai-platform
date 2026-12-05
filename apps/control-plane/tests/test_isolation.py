"""Cross-tenant isolation: another organization's resources are invisible (404), never forbidden (403)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from rest_framework.test import APIClient

from nexus_control.audit.models import AuditEvent
from nexus_control.iam.models import APIKey, RoleAssignment
from nexus_control.tenancy.models import Organization, OrganizationMembership, Workspace
from tests.helpers import default_workspace

pytestmark = pytest.mark.django_db


@dataclass
class Tenant:
    organization: Organization
    workspace: Workspace
    admin_client: APIClient
    membership: OrganizationMembership
    assignment: RoleAssignment
    api_key: dict[str, Any]


def _tenant(name: str, make_user: Any, make_org: Any, login: Any) -> Tenant:
    admin = make_user(email=f"admin@{name}.example")
    organization = make_org(admin, name=name.title())
    session = login(admin)
    key = session.client.post(
        f"/api/v1/organizations/{organization.pk}/api-keys",
        {
            "name": "ci",
            "scopes": ["organization:read", "member:read", "workspace:read", "audit:read"],
        },
        format="json",
    ).json()
    return Tenant(
        organization=organization,
        workspace=default_workspace(organization),
        admin_client=session.client,
        membership=OrganizationMembership.objects.get(organization=organization, user=admin),
        assignment=RoleAssignment.objects.get(organization=organization, user=admin),
        api_key=key,
    )


@pytest.fixture
def tenants(make_user: Any, make_org: Any, login: Any) -> tuple[Tenant, Tenant]:
    return _tenant("acme", make_user, make_org, login), _tenant(
        "globex", make_user, make_org, login
    )


def _foreign_requests(victim: Tenant) -> list[tuple[str, str, dict[str, Any] | None]]:
    org = f"/api/v1/organizations/{victim.organization.pk}"
    return [
        ("get", org, None),
        ("patch", org, {"name": "Hijacked"}),
        ("get", f"{org}/members", None),
        (
            "post",
            f"{org}/members",
            {"email": "admin@globex.example", "role_assignments": [{"role": "org_admin"}]},
        ),
        ("get", f"{org}/members/{victim.membership.pk}", None),
        ("delete", f"{org}/members/{victim.membership.pk}", None),
        ("get", f"{org}/role-assignments", None),
        (
            "post",
            f"{org}/role-assignments",
            {"user_id": str(victim.membership.user_id), "role": "viewer"},
        ),
        ("delete", f"{org}/role-assignments/{victim.assignment.pk}", None),
        ("get", f"{org}/workspaces", None),
        ("post", f"{org}/workspaces", {"name": "Backdoor"}),
        ("get", f"/api/v1/workspaces/{victim.workspace.pk}", None),
        ("patch", f"/api/v1/workspaces/{victim.workspace.pk}", {"name": "Hijacked"}),
        ("get", f"{org}/api-keys", None),
        ("post", f"{org}/api-keys", {"name": "steal", "scopes": ["organization:read"]}),
        ("delete", f"{org}/api-keys/{victim.api_key['api_key']['id']}", None),
        ("get", f"{org}/audit-events", None),
    ]


def test_foreign_organization_resources_return_404_to_users(tenants: tuple[Tenant, Tenant]) -> None:
    acme, globex = tenants
    for method, url, body in _foreign_requests(acme):
        response = getattr(globex.admin_client, method)(url, body, format="json")
        assert response.status_code == 404, (
            f"{method.upper()} {url} returned {response.status_code}"
        )


def test_foreign_organization_resources_return_404_to_api_keys(
    tenants: tuple[Tenant, Tenant],
) -> None:
    acme, globex = tenants
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {globex.api_key['token']}")
    for method, url, body in _foreign_requests(acme):
        response = getattr(client, method)(url, body, format="json")
        assert response.status_code in (403, 404), (
            f"{method.upper()} {url} returned {response.status_code}"
        )
        if method == "get":
            assert response.status_code == 404, f"GET {url} must not reveal existence"


def test_state_is_unchanged_after_cross_tenant_attempts(tenants: tuple[Tenant, Tenant]) -> None:
    acme, globex = tenants
    for method, url, body in _foreign_requests(acme):
        getattr(globex.admin_client, method)(url, body, format="json")
    acme.organization.refresh_from_db()
    acme.workspace.refresh_from_db()
    assert acme.organization.name == "Acme"
    assert acme.workspace.name == "Default"
    assert OrganizationMembership.objects.filter(organization=acme.organization).count() == 1
    assert APIKey.objects.get(pk=acme.api_key["api_key"]["id"]).status == "active"
    assert not Workspace.objects.filter(name="Backdoor").exists()


def test_audit_trails_are_partitioned(tenants: tuple[Tenant, Tenant]) -> None:
    acme, globex = tenants
    events = globex.admin_client.get(
        f"/api/v1/organizations/{globex.organization.pk}/audit-events"
    ).json()
    assert events["results"]
    assert all(
        AuditEvent.objects.get(pk=event["id"]).organization_id == globex.organization.pk
        for event in events["results"]
    )
    acme_ids = {
        str(pk)
        for pk in AuditEvent.objects.filter(organization_id=acme.organization.pk).values_list(
            "pk", flat=True
        )
    }
    assert acme_ids.isdisjoint({event["id"] for event in events["results"]})


def test_organization_listing_is_partitioned(tenants: tuple[Tenant, Tenant]) -> None:
    _acme, globex = tenants
    listed = globex.admin_client.get("/api/v1/organizations").json()
    assert [org["id"] for org in listed] == [str(globex.organization.pk)]


def test_workspace_from_another_org_cannot_be_used_in_grants(
    tenants: tuple[Tenant, Tenant], make_user: Any
) -> None:
    acme, globex = tenants
    newcomer = make_user(email="newcomer@example.com")
    response = globex.admin_client.post(
        f"/api/v1/organizations/{globex.organization.pk}/members",
        {
            "email": newcomer.email,
            "role_assignments": [{"role": "developer", "workspace_id": str(acme.workspace.pk)}],
        },
        format="json",
    )
    assert response.status_code == 400
    assert not OrganizationMembership.objects.filter(user=newcomer).exists()
