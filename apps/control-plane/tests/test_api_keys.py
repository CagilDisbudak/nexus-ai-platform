"""API key lifecycle, authentication, scope intersection, and restrictions."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from nexus_control.audit.models import AuditEvent
from nexus_control.iam.models import APIKey
from nexus_control.tenancy.models import OrganizationMembership, Workspace
from tests.helpers import PASSWORD, default_workspace

pytestmark = pytest.mark.django_db


def create_key(client: APIClient, organization: Any, **payload: Any) -> Any:
    body = {"name": "automation", "scopes": ["organization:read", "member:read"], **payload}
    return client.post(f"/api/v1/organizations/{organization.pk}/api-keys", body, format="json")


def key_client(token: str, header: str = "bearer") -> APIClient:
    client = APIClient()
    if header == "bearer":
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    else:
        client.credentials(HTTP_X_API_KEY=token)
    return client


class TestLifecycle:
    def test_create_returns_secret_once_and_stores_only_a_hash(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        response = create_key(login(admin).client, organization)

        assert response.status_code == 201
        assert response["Cache-Control"] == "no-store"
        token = response.json()["token"]
        api_key = APIKey.objects.get()
        assert token.startswith(f"nxs_{api_key.prefix}_")
        assert token.split("_", 2)[2] not in api_key.secret_hash
        assert len(api_key.secret_hash) == 64
        assert (api_key.expires_at - timezone.now()).days in (89, 90)
        listed = login(admin).client.get(f"/api/v1/organizations/{organization.pk}/api-keys").json()
        assert "token" not in listed["results"][0]
        assert "secret_hash" not in listed["results"][0]
        event = AuditEvent.objects.get(action="api_key.created")
        assert event.metadata["prefix"] == api_key.prefix
        assert token not in str(event.metadata)

    @pytest.mark.parametrize("header", ["bearer", "x-api-key"])
    def test_key_authenticates_within_its_scopes(
        self, header: str, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        token = create_key(login(admin).client, organization).json()["token"]
        client = key_client(token, header)

        assert client.get(f"/api/v1/organizations/{organization.pk}").status_code == 200
        assert client.get(f"/api/v1/organizations/{organization.pk}/members").status_code == 200
        # audit:read is held by the owner but not granted to the key.
        assert (
            client.get(f"/api/v1/organizations/{organization.pk}/audit-events").status_code == 403
        )
        assert APIKey.objects.get().last_used_at is not None
        assert [org["id"] for org in client.get("/api/v1/organizations").json()] == [
            str(organization.pk)
        ]

    def test_revoked_and_expired_keys_are_rejected(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        session = login(admin)
        created = create_key(session.client, organization).json()
        client = key_client(created["token"])
        url = f"/api/v1/organizations/{organization.pk}"

        revoke = session.client.delete(f"{url}/api-keys/{created['api_key']['id']}")
        assert revoke.status_code == 204
        assert client.get(url).status_code == 401
        assert (
            session.client.delete(f"{url}/api-keys/{created['api_key']['id']}").status_code == 204
        )

        expired = create_key(session.client, organization).json()
        APIKey.objects.filter(pk=expired["api_key"]["id"]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        assert key_client(expired["token"]).get(url).status_code == 401

    def test_malformed_or_unknown_keys_fail(self, api: APIClient) -> None:
        assert key_client("nxs_short").get("/api/v1/users/me").status_code == 401
        unknown = "nxs_abcdefghijkl_" + "A" * 43
        assert key_client(unknown).get("/api/v1/users/me").status_code == 401

    def test_tampered_secret_fails(self, login: Any, make_user: Any, make_org: Any) -> None:
        admin = make_user()
        organization = make_org(admin)
        token = create_key(login(admin).client, organization).json()["token"]
        tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
        assert (
            key_client(tampered).get(f"/api/v1/organizations/{organization.pk}").status_code == 401
        )


class TestScopeRules:
    def test_scopes_must_be_held_by_the_creator(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, dev, admin=admin)
        response = create_key(login(dev).client, organization, scopes=["audit:read"])
        assert response.status_code == 403

    def test_access_management_scopes_are_never_grantable(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        response = create_key(
            login(admin).client, organization, scopes=["member:manage", "api_key:create"]
        )
        assert response.status_code == 400
        assert len(response.json()["errors"]) == 2

    def test_expiry_is_bounded(self, login: Any, make_user: Any, make_org: Any) -> None:
        admin = make_user()
        organization = make_org(admin)
        assert create_key(login(admin).client, organization, expires_in_days=366).status_code == 400

    def test_keys_cannot_manage_accounts_organizations_or_keys(
        self, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        client = key_client(create_key(login(admin).client, organization).json()["token"])
        assert (
            client.post("/api/v1/organizations", {"name": "Shadow Org"}, format="json").status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/users/me/password",
                {"current_password": PASSWORD, "new_password": "attacker-chosen-password-1"},
                format="json",
            ).status_code
            == 403
        )
        assert client.get("/api/v1/users/me/sessions").status_code == 403
        assert create_key(client, organization).status_code == 403
        membership = OrganizationMembership.objects.get(organization=organization, user=admin)
        leave = client.delete(f"/api/v1/organizations/{organization.pk}/members/{membership.pk}")
        assert leave.status_code == 403
        assert OrganizationMembership.objects.filter(pk=membership.pk).exists()
        assert client.get("/api/v1/users/me").status_code == 200

    def test_workspace_restricted_key(self, login: Any, make_user: Any, make_org: Any) -> None:
        admin = make_user()
        organization = make_org(admin)
        session = login(admin)
        default = default_workspace(organization)
        other = Workspace.objects.create(organization=organization, name="Other", slug="other")

        org_scope = create_key(
            session.client, organization, scopes=["audit:read"], workspace_id=str(default.pk)
        )
        assert org_scope.status_code == 400
        created = create_key(
            session.client, organization, scopes=["workspace:read"], workspace_id=str(default.pk)
        )
        assert created.status_code == 201
        client = key_client(created.json()["token"])

        listed = client.get(f"/api/v1/organizations/{organization.pk}/workspaces").json()
        assert [w["id"] for w in listed] == [str(default.pk)]
        assert client.get(f"/api/v1/workspaces/{default.pk}").status_code == 200
        assert client.get(f"/api/v1/workspaces/{other.pk}").status_code == 404

    def test_key_loses_power_when_owner_loses_roles(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, auditor = make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, auditor, admin=admin, roles=[("auditor", None)])
        token = create_key(login(auditor).client, organization, scopes=["audit:read"]).json()[
            "token"
        ]
        client = key_client(token)
        url = f"/api/v1/organizations/{organization.pk}/audit-events"
        assert client.get(url).status_code == 200

        from nexus_control.iam.models import RoleAssignment

        RoleAssignment.objects.filter(user=auditor).update(
            role_id=RoleAssignment.objects.get(user=admin).role_id
        )
        RoleAssignment.objects.filter(user=auditor).delete()
        assert client.get(url).status_code == 403

    def test_listing_and_revoking_other_peoples_keys(
        self, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, dev, auditor = make_user(), make_user(), make_user()
        organization = make_org(admin)
        add_member(organization, dev, admin=admin)
        add_member(organization, auditor, admin=admin, roles=[("auditor", None)])
        dev_key = create_key(login(dev).client, organization, scopes=["organization:read"]).json()[
            "api_key"
        ]
        create_key(login(admin).client, organization)
        base = f"/api/v1/organizations/{organization.pk}/api-keys"

        assert login(dev).client.get(base).json()["count"] == 1
        assert login(auditor).client.get(base).json()["count"] == 2
        assert login(auditor).client.get(f"{base}?owner=me").json()["count"] == 0
        assert login(auditor).client.delete(f"{base}/{dev_key['id']}").status_code == 403
        assert login(admin).client.delete(f"{base}/{dev_key['id']}").status_code == 204
