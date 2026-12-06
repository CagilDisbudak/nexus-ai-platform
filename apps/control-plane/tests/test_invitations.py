"""Invitation links (IAM-016) and invite-only registration (IAM-014)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from nexus_control.audit.models import AuditEvent
from nexus_control.config import get_settings
from nexus_control.iam.models import Permission, Role, RoleAssignment
from nexus_control.tenancy.models import Invitation, Organization, OrganizationMembership
from tests.conftest import Session
from tests.helpers import PASSWORD, assignments_of, default_workspace

pytestmark = pytest.mark.django_db


def invite(session: Session, organization: Organization, email: str, **extra: Any) -> Any:
    body = {"email": email, "role_assignments": [{"role": "developer"}], **extra}
    return session.client.post(
        f"/api/v1/organizations/{organization.pk}/invitations", body, format="json"
    )


def token_of(response: Any) -> str:
    assert response.status_code == 201, response.content
    return str(response.json()["token"])


def _shape(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shape(item) for item in value]
    return type(value).__name__


@pytest.fixture
def org(make_user: Any, make_org: Any, login: Any) -> tuple[Organization, Session]:
    admin = make_user(email="admin@acme.example")
    return make_org(admin, name="Acme Corp"), login(admin)


def set_registration_mode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    config = get_settings().model_copy(update={"registration_mode": mode})
    monkeypatch.setattr("nexus_control.accounts.services.get_settings", lambda: config)


class TestCreation:
    def test_response_never_reveals_whether_the_email_is_known(
        self,
        org: tuple[Organization, Session],
        make_user: Any,
        add_member: Any,
    ) -> None:
        organization, admin = org
        member = make_user(email="member@acme.example")
        add_member(organization, member, admin=admin.user)
        make_user(email="registered@example.com")
        responses = [
            invite(admin, organization, "member@acme.example"),
            invite(admin, organization, "registered@example.com"),
            invite(admin, organization, "Nobody@Example.com"),
        ]
        assert {response.status_code for response in responses} == {201}
        shapes = [_shape(response.json()) for response in responses]
        assert shapes[0] == shapes[1] == shapes[2]
        body = responses[2].json()
        assert set(body) == {"invitation", "token", "accept_path"}
        assert body["token"].startswith("nxi_")
        assert body["accept_path"] == f"/invitations/{body['token']}"
        assert body["invitation"]["email"] == "nobody@example.com"
        assert body["invitation"]["status"] == "valid"
        assert body["invitation"]["role_assignments"] == [
            {"role": "developer", "workspace_id": None}
        ]
        assert responses[2]["Cache-Control"] == "no-store"
        expires = Invitation.objects.get(pk=body["invitation"]["id"]).expires_at
        assert timedelta(days=6, hours=23) < expires - timezone.now() <= timedelta(days=7)
        # Only a keyed hash is stored, and the token never reaches the audit trail.
        stored = Invitation.objects.get(pk=body["invitation"]["id"])
        assert body["token"] not in stored.token_hash
        events = AuditEvent.objects.filter(action="invitation.created")
        assert events.count() == 3
        assert all(body["token"] not in str(event.metadata) for event in events)

    def test_listing_and_filters_never_return_tokens(
        self, org: tuple[Organization, Session]
    ) -> None:
        organization, admin = org
        token = token_of(invite(admin, organization, "a@example.com"))
        invite(admin, organization, "b@example.com")
        url = f"/api/v1/organizations/{organization.pk}/invitations"
        listed = admin.client.get(url).json()
        assert listed["count"] == 2
        assert token not in str(listed)
        assert "token" not in listed["results"][0]
        assert admin.client.get(f"{url}?status=valid").json()["count"] == 2
        for status in ("expired", "accepted", "revoked"):
            assert admin.client.get(f"{url}?status={status}").json()["count"] == 0
        assert admin.client.get(f"{url}?status=bogus").status_code == 400

    def test_validation_and_permissions(
        self,
        org: tuple[Organization, Session],
        make_user: Any,
        make_org: Any,
        add_member: Any,
        login: Any,
    ) -> None:
        organization, admin = org
        assert invite(admin, organization, "x@example.com", role_assignments=[]).status_code == 400
        assert (
            invite(
                admin, organization, "x@example.com", role_assignments=[{"role": "nope"}]
            ).status_code
            == 400
        )
        foreign = default_workspace(make_org(make_user(), name="Globex"))
        assert (
            invite(
                admin,
                organization,
                "x@example.com",
                role_assignments=[{"role": "developer", "workspace_id": str(foreign.pk)}],
            ).status_code
            == 400
        )
        developer = make_user()
        add_member(organization, developer, admin=admin.user)
        assert invite(login(developer), organization, "x@example.com").status_code == 403

    def test_inviting_cannot_escalate(
        self, org: tuple[Organization, Session], make_user: Any, login: Any
    ) -> None:
        organization, _admin = org
        role = Role.objects.create(
            organization=organization,
            key="people_ops",
            name="People Ops",
            scope_level="organization",
        )
        role.permissions.set(Permission.objects.filter(code__in=["member:read", "member:manage"]))
        people_ops = make_user()
        OrganizationMembership.objects.create(organization=organization, user=people_ops)
        RoleAssignment.objects.create(
            scope_type="organization", organization=organization, role=role, user=people_ops
        )
        session = login(people_ops)
        escalate = invite(
            session, organization, "x@example.com", role_assignments=[{"role": "org_admin"}]
        )
        assert escalate.status_code == 403
        allowed = invite(
            session, organization, "x@example.com", role_assignments=[{"role": "people_ops"}]
        )
        assert allowed.status_code == 201


class TestPreview:
    def test_public_preview_reveals_only_the_minimum(
        self, org: tuple[Organization, Session], api: APIClient
    ) -> None:
        organization, admin = org
        token = token_of(invite(admin, organization, "grace.hopper@example.com"))
        response = api.get(f"/api/v1/invitations/{token}")
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"organization_name", "email_masked", "expires_at", "status"}
        assert body["organization_name"] == "Acme Corp"
        assert body["email_masked"] == "g***@example.com"
        assert body["status"] == "valid"
        assert api.get("/api/v1/invitations/nxi_" + "A" * 43).status_code == 404
        assert api.get("/api/v1/invitations/not-a-token").status_code == 404


class TestAcceptance:
    def test_accept_joins_with_the_invited_roles(
        self, org: tuple[Organization, Session], make_user: Any, login: Any, api: APIClient
    ) -> None:
        organization, admin = org
        workspace = default_workspace(organization)
        token = token_of(
            invite(
                admin,
                organization,
                "Grace@Example.com",
                role_assignments=[
                    {"role": "viewer"},
                    {"role": "developer", "workspace_id": str(workspace.pk)},
                ],
            )
        )
        grace = make_user(email="grace@example.com")
        session = login(grace)
        response = session.client.post(f"/api/v1/invitations/{token}/accept", {}, format="json")
        assert response.status_code == 200, response.content
        assert response.json()["id"] == str(organization.pk)
        assert {role["role"] for role in response.json()["my_roles"]} == {"viewer", "developer"}
        assert assignments_of(grace, organization) == [
            ("developer", "workspace"),
            ("viewer", "organization"),
        ]
        membership = OrganizationMembership.objects.get(organization=organization, user=grace)
        assert membership.added_by == admin.user
        assert RoleAssignment.objects.filter(user=grace, created_by=admin.user).count() == 2
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        assert {"invitation.accepted", "member.added", "role_assignment.created"} <= actions
        assert api.get(f"/api/v1/invitations/{token}").json()["status"] == "accepted"
        # Single use.
        again = session.client.post(f"/api/v1/invitations/{token}/accept", {}, format="json")
        assert again.status_code == 409
        assert again.json()["code"] == "invitation_already_accepted"
        listed = admin.client.get(f"/api/v1/organizations/{organization.pk}/invitations").json()
        assert listed["results"][0]["accepted_by"]["email"] == "grace@example.com"

    def test_refusals(
        self,
        org: tuple[Organization, Session],
        make_user: Any,
        add_member: Any,
        login: Any,
    ) -> None:
        organization, admin = org
        token = token_of(invite(admin, organization, "ada@example.com"))
        intruder = login(make_user(email="eve@example.com"))
        mismatch = intruder.client.post(f"/api/v1/invitations/{token}/accept", {}, format="json")
        assert mismatch.status_code == 403
        assert mismatch.json()["code"] == "invitation_email_mismatch"
        assert (
            APIClient().post(f"/api/v1/invitations/{token}/accept", {}, format="json").status_code
            == 401
        )
        assert (
            intruder.client.post(
                "/api/v1/invitations/nxi_" + "B" * 43 + "/accept", {}, format="json"
            ).status_code
            == 404
        )
        # Already a member.
        member = make_user(email="member@acme.example")
        add_member(organization, member, admin=admin.user)
        member_token = token_of(invite(admin, organization, "member@acme.example"))
        existing = login(member).client.post(
            f"/api/v1/invitations/{member_token}/accept", {}, format="json"
        )
        assert existing.status_code == 409
        assert existing.json()["code"] == "already_member"
        # API keys cannot accept invitations.
        ada = make_user(email="ada@example.com")
        other_org_admin = login(ada)
        own_org = other_org_admin.client.post(
            "/api/v1/organizations", {"name": "Ada Labs"}, format="json"
        ).json()
        key = other_org_admin.client.post(
            f"/api/v1/organizations/{own_org['id']}/api-keys",
            {"name": "k", "scopes": ["organization:read"]},
            format="json",
        ).json()["token"]
        keyed = APIClient()
        keyed.credentials(HTTP_AUTHORIZATION=f"Bearer {key}")
        assert (
            keyed.post(f"/api/v1/invitations/{token}/accept", {}, format="json").status_code == 403
        )
        assert not OrganizationMembership.objects.filter(
            organization=organization, user=ada
        ).exists()

    def test_expired_and_revoked_invitations(
        self, org: tuple[Organization, Session], make_user: Any, login: Any, api: APIClient
    ) -> None:
        organization, admin = org
        session = login(make_user(email="ada@example.com"))
        expired_token = token_of(invite(admin, organization, "ada@example.com"))
        Invitation.objects.filter(email="ada@example.com").update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        assert api.get(f"/api/v1/invitations/{expired_token}").json()["status"] == "expired"
        expired = session.client.post(
            f"/api/v1/invitations/{expired_token}/accept", {}, format="json"
        )
        assert expired.status_code == 409
        assert expired.json()["code"] == "invitation_expired"

        created = invite(admin, organization, "ada@example.com").json()
        revoke_url = f"/api/v1/organizations/{organization.pk}/invitations/{created['invitation']['id']}/revoke"
        revoked = admin.client.post(revoke_url, {}, format="json")
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
        assert admin.client.post(revoke_url, {}, format="json").status_code == 200
        assert AuditEvent.objects.filter(action="invitation.revoked").count() == 1
        refused = session.client.post(
            f"/api/v1/invitations/{created['token']}/accept", {}, format="json"
        )
        assert refused.status_code == 409
        assert refused.json()["code"] == "invitation_revoked"

        accepted = invite(admin, organization, "ada@example.com").json()
        session.client.post(f"/api/v1/invitations/{accepted['token']}/accept", {}, format="json")
        late = admin.client.post(
            f"/api/v1/organizations/{organization.pk}/invitations/{accepted['invitation']['id']}/revoke",
            {},
            format="json",
        )
        assert late.status_code == 409
        missing = admin.client.post(
            f"/api/v1/organizations/{organization.pk}/invitations/{uuid.uuid4()}/revoke",
            {},
            format="json",
        )
        assert missing.status_code == 404

    def test_invitation_stops_working_when_the_inviter_cannot_grant_anymore(
        self,
        org: tuple[Organization, Session],
        make_user: Any,
        add_member: Any,
        login: Any,
    ) -> None:
        organization, admin = org
        second_admin = make_user(email="second@acme.example")
        add_member(organization, second_admin, admin=admin.user, roles=[("org_admin", None)])
        token = token_of(invite(login(second_admin), organization, "ada@example.com"))
        RoleAssignment.objects.filter(user=second_admin).delete()
        response = login(make_user(email="ada@example.com")).client.post(
            f"/api/v1/invitations/{token}/accept", {}, format="json"
        )
        assert response.status_code == 409
        assert response.json()["code"] == "invitation_invalid"
        assert not OrganizationMembership.objects.filter(user__email="ada@example.com").exists()

        # Still able to manage members, but no longer holding the invited role's permissions.
        token = token_of(invite(admin, organization, "lin@example.com"))
        people_ops = Role.objects.create(
            organization=organization,
            key="people_ops",
            name="People Ops",
            scope_level="organization",
        )
        people_ops.permissions.set(
            Permission.objects.filter(code__in=["member:read", "member:manage"])
        )
        RoleAssignment.objects.create(
            scope_type="organization", organization=organization, role=people_ops, user=second_admin
        )
        Invitation.objects.filter(email="lin@example.com").update(created_by=second_admin)
        lin = login(make_user(email="lin@example.com"))
        refused = lin.client.post(f"/api/v1/invitations/{token}/accept", {}, format="json")
        assert refused.status_code == 409
        assert refused.json()["code"] == "invitation_invalid"


class TestRegistration:
    def _register(self, api: APIClient, email: str, **extra: Any) -> Any:
        return api.post(
            "/api/v1/auth/register",
            {"email": email, "password": PASSWORD, "display_name": "Ada", **extra},
            format="json",
        )

    def test_invite_only_requires_a_matching_invitation(
        self,
        org: tuple[Organization, Session],
        api: APIClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        organization, admin = org
        set_registration_mode(monkeypatch, "invite_only")
        missing = self._register(api, "ada@example.com")
        assert missing.status_code == 403
        assert missing.json()["code"] == "invitation_required"
        unknown = self._register(api, "ada@example.com", invitation_token="nxi_" + "C" * 43)
        assert unknown.status_code == 400
        token = token_of(invite(admin, organization, "ada@example.com"))
        mismatch = self._register(api, "eve@example.com", invitation_token=token)
        assert mismatch.status_code == 403
        assert mismatch.json()["code"] == "invitation_email_mismatch"
        weak = self._register(api, "ada@example.com", invitation_token=token, password="123")
        assert weak.status_code == 400

        registered = self._register(api, "ADA@example.com", invitation_token=token)
        assert registered.status_code == 201, registered.content
        assert OrganizationMembership.objects.filter(
            organization=organization, user__email="ada@example.com"
        ).exists()
        reused = self._register(api, "ada2@example.com", invitation_token=token)
        assert reused.status_code == 409
        event = AuditEvent.objects.get(action="auth.user.registered")
        assert event.metadata["invitation_id"]

    def test_open_mode_accepts_an_optional_invitation(
        self, org: tuple[Organization, Session], api: APIClient
    ) -> None:
        organization, admin = org
        assert self._register(api, "solo@example.com").status_code == 201
        token = token_of(invite(admin, organization, "joiner@example.com"))
        joined = self._register(api, "joiner@example.com", invitation_token=token)
        assert joined.status_code == 201
        assert OrganizationMembership.objects.filter(
            organization=organization, user__email="joiner@example.com"
        ).exists()
        assert not OrganizationMembership.objects.filter(user__email="solo@example.com").exists()

    def test_disabled_mode_refuses_even_with_an_invitation(
        self,
        org: tuple[Organization, Session],
        api: APIClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        organization, admin = org
        token = token_of(invite(admin, organization, "ada@example.com"))
        set_registration_mode(monkeypatch, "disabled")
        response = self._register(api, "ada@example.com", invitation_token=token)
        assert response.status_code == 403
        assert response.json()["code"] == "registration_disabled"
