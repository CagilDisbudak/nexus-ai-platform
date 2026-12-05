"""Authentication: registration, login, token validation, rotation, revocation, throttling."""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

import jwt
import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from nexus_control.accounts.keys import get_key_ring
from nexus_control.accounts.models import AuthSession, RefreshToken, User
from nexus_control.accounts.tokens import ACCESS, issue_token
from nexus_control.audit.models import AuditEvent
from nexus_control.common.ids import uuid7
from nexus_control.config import get_settings
from tests.helpers import PASSWORD

pytestmark = pytest.mark.django_db

ME = "/api/v1/users/me"


def register(api: APIClient, email: str = "Ada@Example.com", **extra: Any) -> Any:
    payload = {"email": email, "password": PASSWORD, "display_name": "Ada Lovelace", **extra}
    return api.post("/api/v1/auth/register", payload, format="json")


def login(api: APIClient, email: str, password: str = PASSWORD, **extra: Any) -> Any:
    return api.post(
        "/api/v1/auth/login", {"email": email, "password": password, **extra}, format="json"
    )


class TestRegistration:
    def test_register_creates_user_session_and_refresh_cookie(self, api: APIClient) -> None:
        response = register(api)

        assert response.status_code == 201
        body = response.json()
        assert body["token_type"] == "Bearer"
        assert body["user"]["email"] == "ada@example.com"
        assert "refresh_token" not in body
        assert response["Cache-Control"] == "no-store"
        cookie = response.cookies["nexus_refresh"]
        assert cookie["httponly"] is True
        assert cookie["samesite"] == "Strict"
        assert cookie["path"] == "/api/v1/auth"
        user = User.objects.get(email="ada@example.com")
        assert user.password.startswith("argon2$argon2id$v=19$m=19456,t=2,p=1$")
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        assert {"auth.user.registered", "auth.login.succeeded"} <= actions

    def test_access_token_from_registration_authenticates(self, api: APIClient) -> None:
        token = register(api).json()["access_token"]
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        response = api.get(ME)
        assert response.status_code == 200
        assert response.json()["display_name"] == "Ada Lovelace"

    def test_duplicate_email_is_rejected_case_insensitively(self, api: APIClient) -> None:
        register(api, email="ada@example.com")
        response = register(api, email="ADA@example.COM")
        assert response.status_code == 409
        assert response.json()["code"] == "email_taken"

    def test_weak_password_returns_field_errors(self, api: APIClient) -> None:
        response = register(api, password="12345678")
        assert response.status_code == 400
        problem = response.json()
        assert response["Content-Type"] == "application/problem+json"
        assert problem["code"] == "validation_error"
        assert {error["field"] for error in problem["errors"]} == {"password"}

    def test_registration_can_be_disabled(
        self, api: APIClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config = get_settings().model_copy(update={"registration_mode": "disabled"})
        monkeypatch.setattr("nexus_control.accounts.services.get_settings", lambda: config)
        response = register(api)
        assert response.status_code == 403
        assert response.json()["code"] == "registration_disabled"
        assert not User.objects.exists()

    def test_form_encoded_bodies_are_rejected(self, api: APIClient) -> None:
        response = api.post("/api/v1/auth/register", {"email": "a@example.com"})
        assert response.status_code == 415


class TestLogin:
    def test_login_succeeds_with_body_transport(self, api: APIClient, make_user: Any) -> None:
        make_user(email="grace@example.com")
        response = login(api, "Grace@Example.com", refresh_token_transport="body")
        assert response.status_code == 200
        body = response.json()
        assert body["refresh_token"]
        assert "nexus_refresh" not in response.cookies
        assert body["expires_in"] <= get_settings().access_token_ttl_seconds

    def test_wrong_password_is_generic_and_audited(self, api: APIClient, make_user: Any) -> None:
        user = make_user(email="grace@example.com")
        response = login(api, "grace@example.com", password="not-the-password-123")
        assert response.status_code == 401
        assert response["WWW-Authenticate"].startswith("Bearer")
        assert response.json()["detail"] == "Invalid email or password."
        event = AuditEvent.objects.get(action="auth.login.failed")
        assert event.actor_id == str(user.pk)
        assert event.outcome == "failure"

    def test_unknown_email_is_indistinguishable_and_not_stored_in_clear(
        self, api: APIClient
    ) -> None:
        response = login(api, "nobody@example.com")
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid email or password."
        event = AuditEvent.objects.get(action="auth.login.failed")
        assert event.actor_type == "anonymous"
        assert "nobody@example.com" not in str(event.metadata)
        assert len(event.metadata["email_fingerprint"]) == 16

    def test_inactive_user_cannot_login(self, api: APIClient, make_user: Any) -> None:
        make_user(email="old@example.com").__class__.objects.filter(email="old@example.com").update(
            is_active=False
        )
        assert login(api, "old@example.com").status_code == 401


class TestAccessTokenValidation:
    def test_missing_token_returns_401_with_challenge(self, api: APIClient) -> None:
        response = api.get(ME)
        assert response.status_code == 401
        assert response.json()["code"] == "not_authenticated"
        assert "Bearer" in response["WWW-Authenticate"]

    def test_garbage_token_is_rejected(self, api: APIClient) -> None:
        api.credentials(HTTP_AUTHORIZATION="Bearer not-a-jwt")
        assert api.get(ME).status_code == 401

    def test_refresh_token_cannot_be_used_as_access_token(
        self, api: APIClient, make_user: Any
    ) -> None:
        make_user(email="eve@example.com")
        refresh = login(api, "eve@example.com", refresh_token_transport="body").json()[
            "refresh_token"
        ]
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh}")
        assert api.get(ME).status_code == 401

    def test_expired_access_token_reports_token_expired(
        self, api: APIClient, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())
        past = timezone.now() - timedelta(hours=1)
        expired = issue_token(
            token_type=ACCESS,
            user_id=session.user.pk,
            session_id=session.tokens.session.pk,
            token_id=uuid7(),
            issued_at=past - timedelta(minutes=10),
            expires_at=past,
        )
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {expired.value}")
        response = api.get(ME)
        assert response.status_code == 401
        assert response.json()["code"] == "token_expired"

    def test_algorithm_confusion_with_hs256_is_rejected(
        self, api: APIClient, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())
        claims = jwt.decode(session.access, options={"verify_signature": False})
        forged = jwt.encode(
            claims,
            "attacker-chosen-secret-0123456789abcdef",
            algorithm="HS256",
            headers={"kid": get_key_ring().current.kid},
        )
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {forged}")
        assert api.get(ME).status_code == 401

    def test_jwks_publishes_the_signing_key(
        self, api: APIClient, login: Any, make_user: Any
    ) -> None:
        session = login(make_user())
        response = api.get("/.well-known/jwks.json")
        assert response.status_code == 200
        jwks = response.json()
        kid = jwt.get_unverified_header(session.access)["kid"]
        jwk = next(key for key in jwks["keys"] if key["kid"] == kid)
        assert jwk["alg"] == "RS256"
        assert "d" not in jwk
        public_key = jwt.PyJWK(jwk).key
        decoded = jwt.decode(session.access, public_key, algorithms=["RS256"], audience="nexus-api")
        assert decoded["sid"] == str(session.tokens.session.pk)


class TestRefreshRotation:
    def test_cookie_refresh_rotates_and_issues_new_access_token(
        self, api: APIClient, make_user: Any
    ) -> None:
        make_user(email="rot@example.com")
        login(api, "rot@example.com")
        first_cookie = api.cookies["nexus_refresh"].value

        response = api.post("/api/v1/auth/refresh", {}, format="json")

        assert response.status_code == 200
        assert response.cookies["nexus_refresh"].value != first_cookie
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access_token']}")
        assert api.get(ME).status_code == 200
        assert RefreshToken.objects.filter(used_at__isnull=False).count() == 1

    def test_reuse_within_leeway_is_tolerated(self, api: APIClient, make_user: Any) -> None:
        make_user(email="tabs@example.com")
        refresh = login(api, "tabs@example.com", refresh_token_transport="body").json()[
            "refresh_token"
        ]
        first = api.post("/api/v1/auth/refresh", {"refresh_token": refresh}, format="json")
        second = api.post("/api/v1/auth/refresh", {"refresh_token": refresh}, format="json")
        assert first.status_code == 200
        assert second.status_code == 200
        assert AuthSession.objects.get().revoked_at is None

    def test_reuse_outside_leeway_revokes_the_session(self, api: APIClient, make_user: Any) -> None:
        make_user(email="thief@example.com")
        body = login(api, "thief@example.com", refresh_token_transport="body").json()
        refresh, access = body["refresh_token"], body["access_token"]
        assert (
            api.post("/api/v1/auth/refresh", {"refresh_token": refresh}, format="json").status_code
            == 200
        )
        RefreshToken.objects.filter(used_at__isnull=False).update(
            used_at=timezone.now() - timedelta(minutes=5)
        )

        replay = api.post("/api/v1/auth/refresh", {"refresh_token": refresh}, format="json")

        assert replay.status_code == 401
        assert replay.json()["code"] == "session_revoked"
        session = AuthSession.objects.get()
        assert session.revocation_reason == "refresh_token_reuse"
        assert AuditEvent.objects.filter(action="auth.refresh_token.reuse_detected").exists()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        assert api.get(ME).json()["code"] == "session_revoked"

    def test_refresh_rejects_foreign_origin(self, api: APIClient, make_user: Any) -> None:
        make_user(email="csrf@example.com")
        login(api, "csrf@example.com")
        response = api.post(
            "/api/v1/auth/refresh", {}, format="json", HTTP_ORIGIN="https://evil.example"
        )
        assert response.status_code == 403
        assert response.json()["code"] == "origin_not_allowed"

    def test_refresh_without_token_is_unauthenticated(self, api: APIClient) -> None:
        response = api.post("/api/v1/auth/refresh", {}, format="json")
        assert response.status_code == 401


class TestRevocation:
    def test_logout_revokes_session_and_clears_cookie(self, api: APIClient, make_user: Any) -> None:
        make_user(email="bye@example.com")
        access = login(api, "bye@example.com").json()["access_token"]

        response = api.post("/api/v1/auth/logout", {}, format="json")

        assert response.status_code == 204
        assert response.cookies["nexus_refresh"].value == ""
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        assert api.get(ME).status_code == 401
        assert AuthSession.objects.get().revocation_reason == "logout"
        assert api.post("/api/v1/auth/refresh", {}, format="json").status_code == 401

    def test_logout_with_access_token_only(self, login: Any, make_user: Any) -> None:
        session = login(make_user())
        assert session.client.post("/api/v1/auth/logout", {}, format="json").status_code == 204
        assert session.client.get(ME).status_code == 401

    def test_password_change_revokes_other_sessions(self, login: Any, make_user: Any) -> None:
        user = make_user()
        current, other = login(user), login(user)
        response = current.client.post(
            "/api/v1/users/me/password",
            {"current_password": PASSWORD, "new_password": "an-even-better-passphrase-77"},
            format="json",
        )
        assert response.status_code == 200
        assert response.json() == {"revoked_sessions": 1}
        assert current.client.get(ME).status_code == 200
        assert other.client.get(ME).status_code == 401

    def test_password_change_requires_current_password(self, login: Any, make_user: Any) -> None:
        session = login(make_user())
        response = session.client.post(
            "/api/v1/users/me/password",
            {
                "current_password": "wrong-password-000",
                "new_password": "an-even-better-passphrase-77",
            },
            format="json",
        )
        assert response.status_code == 400
        assert response.json()["errors"][0]["field"] == "current_password"

    def test_sessions_can_be_listed_and_revoked(self, login: Any, make_user: Any) -> None:
        user = make_user()
        current, other = login(user), login(user)
        sessions = current.client.get("/api/v1/users/me/sessions").json()
        assert len(sessions) == 2
        assert [s["is_current"] for s in sessions].count(True) == 1

        revoke = current.client.delete(f"/api/v1/users/me/sessions/{other.tokens.session.pk}")
        assert revoke.status_code == 204
        assert other.client.get(ME).status_code == 401

    def test_cannot_revoke_another_users_session(self, login: Any, make_user: Any) -> None:
        mine, theirs = login(make_user()), login(make_user())
        response = mine.client.delete(f"/api/v1/users/me/sessions/{theirs.tokens.session.pk}")
        assert response.status_code == 404
        assert theirs.client.get(ME).status_code == 200

    def test_profile_update(self, login: Any, make_user: Any) -> None:
        session = login(make_user())
        response = session.client.patch(ME, {"display_name": "  New Name "}, format="json")
        assert response.status_code == 200
        assert response.json()["display_name"] == "New Name"


class TestThrottling:
    def test_login_attempts_per_email_are_limited(
        self, api: APIClient, make_user: Any, settings: Any
    ) -> None:
        make_user(email="target@example.com")
        settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["login_email"] = "3/minute"
        statuses = [
            login(api, "target@example.com", password="wrong-password-xx").status_code
            for _ in range(4)
        ]
        assert statuses == [401, 401, 401, 429]

    def test_throttled_response_has_retry_after(self, api: APIClient, settings: Any) -> None:
        settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["register"] = "1/hour"
        register(api, email="one@example.com")
        response = register(api, email="two@example.com")
        assert response.status_code == 429
        assert response.json()["code"] == "throttled"
        assert int(response["Retry-After"]) > 0


def test_access_token_expiry_is_bounded_by_configuration(login: Any, make_user: Any) -> None:
    session = login(make_user())
    claims = jwt.decode(session.access, options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] == get_settings().access_token_ttl_seconds
    assert claims["exp"] > time.time()
