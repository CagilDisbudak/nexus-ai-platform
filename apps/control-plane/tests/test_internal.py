"""Service-to-service APIs: authorization decisions and idempotent audit ingestion (ADR-0014)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from nexus_control.audit.integrity import verify
from nexus_control.audit.models import AuditEvent
from nexus_control.config import get_settings
from nexus_control.iam.catalog import PERMISSIONS_BY_CODE, ROLES_BY_KEY
from nexus_control.tenancy.models import Workspace
from tests.helpers import default_workspace

pytestmark = pytest.mark.django_db

SERVICE_TOKEN = "gateway-" + "t" * 40


@pytest.fixture(autouse=True)
def _service_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    config = get_settings().model_copy(
        update={"internal_service_tokens": {"llm-gateway": _secret(SERVICE_TOKEN)}}
    )
    monkeypatch.setattr("nexus_control.internal.authentication.get_settings", lambda: config)


def _secret(value: str) -> Any:
    from pydantic import SecretStr

    return SecretStr(value)


@pytest.fixture
def service() -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {SERVICE_TOKEN}")
    return client


def authorize(client: APIClient, **body: Any) -> Any:
    return client.post("/internal/v1/authorize", body, format="json")


class TestServiceAuthentication:
    def test_missing_or_wrong_service_token_is_forbidden(
        self, api: APIClient, login: Any, make_user: Any
    ) -> None:
        token = login(make_user()).access
        assert authorize(api, token=token).status_code == 403
        api.credentials(HTTP_AUTHORIZATION="Bearer " + "x" * 48)
        assert authorize(api, token=token).status_code == 403

    def test_user_tokens_cannot_call_internal_apis(self, login: Any, make_user: Any) -> None:
        session = login(make_user())
        response = authorize(session.client, token=session.access)
        assert response.status_code == 403


class TestAuthorize:
    def test_identity_without_tenant(self, service: APIClient, login: Any, make_user: Any) -> None:
        session = login(make_user(email="ada@example.com"))
        body = authorize(service, token=session.access).json()
        assert body["principal"]["type"] == "user"
        assert body["principal"]["email"] == "ada@example.com"
        assert body["principal"]["session_id"] == str(session.tokens.session.pk)
        assert body["permissions"] == []
        assert body["organization"] is None

    def test_organization_permissions_for_admin(
        self, service: APIClient, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        body = authorize(
            service, token=login(admin).access, organization_id=str(organization.pk)
        ).json()
        assert body["organization"]["slug"] == organization.slug
        assert {"model:configure", "model:read", "usage:read"} <= set(body["permissions"])

    def test_workspace_context_carries_classification_and_workspace_permissions(
        self, service: APIClient, login: Any, make_user: Any, make_org: Any, add_member: Any
    ) -> None:
        admin, developer = make_user(), make_user()
        organization = make_org(admin)
        restricted = Workspace.objects.create(
            organization=organization, name="Vault", slug="vault", data_classification="restricted"
        )
        add_member(organization, developer, admin=admin, roles=[("developer", restricted)])
        body = authorize(
            service,
            token=login(developer).access,
            organization_id=str(organization.pk),
            workspace_id=str(restricted.pk),
        ).json()
        assert body["workspace"] == {
            "id": str(restricted.pk),
            "slug": "vault",
            "data_classification": "restricted",
        }
        assert "model:invoke" in body["permissions"]
        assert "model:configure" not in body["permissions"]

    def test_revoked_and_invalid_tokens_are_unauthenticated(
        self, service: APIClient, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())
        session.client.post("/api/v1/auth/logout", {}, format="json")
        revoked = authorize(service, token=session.access)
        assert revoked.status_code == 401
        assert revoked.json()["code"] == "session_revoked"
        assert authorize(service, token="not-a-token").status_code == 401

    def test_tenant_isolation(
        self, service: APIClient, login: Any, make_user: Any, make_org: Any
    ) -> None:
        alice, bob = make_user(), make_user()
        acme, globex = make_org(alice, name="Acme"), make_org(bob, name="Globex")
        token = login(bob).access
        assert authorize(service, token=token, organization_id=str(acme.pk)).status_code == 404
        assert (
            authorize(
                service, token=token, workspace_id=str(default_workspace(acme).pk)
            ).status_code
            == 404
        )
        mismatch = authorize(
            service,
            token=token,
            organization_id=str(globex.pk),
            workspace_id=str(default_workspace(acme).pk),
        )
        assert mismatch.status_code == 404

    def test_api_key_permissions_are_intersected_with_scopes(
        self, service: APIClient, login: Any, make_user: Any, make_org: Any
    ) -> None:
        admin = make_user()
        organization = make_org(admin)
        workspace = default_workspace(organization)
        created = (
            login(admin)
            .client.post(
                f"/api/v1/organizations/{organization.pk}/api-keys",
                {"name": "bot", "scopes": ["model:invoke"], "workspace_id": str(workspace.pk)},
                format="json",
            )
            .json()
        )
        body = authorize(
            service,
            token=created["token"],
            organization_id=str(organization.pk),
            workspace_id=str(workspace.pk),
        ).json()
        assert body["principal"]["type"] == "api_key"
        assert body["principal"]["api_key_prefix"] == created["api_key"]["prefix"]
        assert set(body["permissions"]) == {"model:invoke", "organization:read", "role:read"}


class TestCatalog:
    def test_model_permissions_and_roles(self) -> None:
        assert PERMISSIONS_BY_CODE["model:invoke"].scope_level == "workspace"
        assert PERMISSIONS_BY_CODE["model:configure"].grantable_to_api_keys is False
        assert "model:invoke" in ROLES_BY_KEY["developer"].permissions
        assert "model:configure" in ROLES_BY_KEY["ai_engineer"].permissions
        assert (
            ROLES_BY_KEY["viewer"].permissions & {"model:invoke", "model:configure", "usage:read"}
            == set()
        )

    def test_knowledge_permissions_and_roles(self) -> None:
        for code in ("knowledge:read", "knowledge:manage", "knowledge:query"):
            assert PERMISSIONS_BY_CODE[code].scope_level == "workspace"
        assert {"knowledge:read", "knowledge:manage", "knowledge:query"} <= ROLES_BY_KEY[
            "ai_engineer"
        ].permissions
        assert {"knowledge:read", "knowledge:query"} <= ROLES_BY_KEY["developer"].permissions
        assert "knowledge:manage" not in ROLES_BY_KEY["developer"].permissions
        # Viewers may ask questions (extractive answers need no model) but cannot change content.
        assert ROLES_BY_KEY["viewer"].permissions & {
            "knowledge:read",
            "knowledge:query",
            "knowledge:manage",
        } == {
            "knowledge:read",
            "knowledge:query",
        }
        for role in ("operator", "security_reviewer", "auditor"):
            assert ROLES_BY_KEY[role].permissions & {"knowledge:manage", "knowledge:query"} == set()
            assert "knowledge:read" in ROLES_BY_KEY[role].permissions


def _external_event(**overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "occurred_at": timezone.now().isoformat(),
        "organization_id": str(uuid.uuid4()),
        "actor": {"type": "user", "id": str(uuid.uuid4()), "label": "ada@example.com"},
        "action": "model.created",
        "resource_type": "model",
        "resource_id": "m-1",
        "outcome": "success",
        "correlation_id": "corr-gw-1",
        "metadata": {"alias": "qwen-local", "api_key": "should-be-redacted"},
    }
    event.update(overrides)
    return event


class TestAuditIngestion:
    def test_events_are_recorded_once_and_verifiable(self, service: APIClient) -> None:
        event = _external_event()
        first = service.post("/internal/v1/audit-events", {"events": [event]}, format="json")
        again = service.post("/internal/v1/audit-events", {"events": [event]}, format="json")
        assert first.json() == {"accepted": 1, "duplicates": 0}
        assert again.json() == {"accepted": 0, "duplicates": 1}
        stored = AuditEvent.objects.get(pk=event["id"])
        assert stored.correlation_id == "corr-gw-1"
        assert stored.metadata == {
            "alias": "qwen-local",
            "api_key": "[REDACTED]",
            "source": "llm-gateway",
        }
        assert verify(stored)

    def test_invalid_batches_are_rejected(self, service: APIClient) -> None:
        bad_action = service.post(
            "/internal/v1/audit-events",
            {"events": [_external_event(action="Model Created")]},
            format="json",
        )
        assert bad_action.status_code == 400
        too_many = service.post(
            "/internal/v1/audit-events",
            {"events": [_external_event() for _ in range(101)]},
            format="json",
        )
        assert too_many.status_code == 400
        assert not AuditEvent.objects.exists()

    def test_ingestion_requires_service_authentication(self, api: APIClient) -> None:
        response = api.post(
            "/internal/v1/audit-events", {"events": [_external_event()]}, format="json"
        )
        assert response.status_code == 403
