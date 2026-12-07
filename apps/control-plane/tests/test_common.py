"""Cross-cutting behavior: configuration, correlation IDs, errors, limits, health, IDs, OpenAPI."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.test import RequestFactory
from rest_framework.test import APIClient

from nexus_control.common.ids import uuid7, uuid7_timestamp_ms
from nexus_control.common.network import get_client_ip
from nexus_control.common.redaction import sanitize
from nexus_control.config import ConfigurationError, Settings

STRONG_SECRET = "s3cure-" + "x" * 60


class TestConfiguration:
    def test_development_requires_a_secret(self) -> None:
        with pytest.raises(ConfigurationError, match="make env"):
            Settings(environment="development", database_url="postgresql://u:p@h/db")

    def test_production_rejects_insecure_settings(self) -> None:
        with pytest.raises(ConfigurationError) as error:
            Settings(
                environment="production",
                secret_key="change-me",
                debug=True,
                allowed_hosts="*",
                jwt_auto_generate_keys=True,
                cookie_secure=False,
                database_url=None,
                redis_url=None,
            )
        message = str(error.value)
        for fragment in (
            "NEXUS_SECRET_KEY",
            "NEXUS_DEBUG",
            "NEXUS_DATABASE_URL",
            "NEXUS_REDIS_URL",
            "NEXUS_ALLOWED_HOSTS",
            "NEXUS_JWT_PRIVATE_KEY_FILE",
            "NEXUS_COOKIE_SECURE",
        ):
            assert fragment in message

    def test_valid_production_configuration(self, tmp_path: Path) -> None:
        settings = Settings(
            environment="production",
            secret_key=STRONG_SECRET,
            database_url="postgresql://nexus:pw@db:5432/nexus_control",
            redis_url="redis://:pw@redis:6379/0",
            allowed_hosts="nexus.example.com, api.nexus.example.com",
            jwt_private_key_file=tmp_path / "key.pem",
        )
        assert settings.allowed_hosts == ["nexus.example.com", "api.nexus.example.com"]
        assert settings.effective_cookie_secure is True
        assert settings.effective_jwt_auto_generate is False
        assert settings.database.port == 5432
        assert settings.database.name == "nexus_control"

    def test_approval_service_lists(self, monkeypatch: pytest.MonkeyPatch) -> None:
        defaults = Settings(environment="test")
        assert defaults.approval_services == ["mcp-hub", "agent-engine", "workflow-worker"]
        assert defaults.delegation_services == ["agent-engine", "knowledge-engine"]
        assert defaults.approval_readers == ["mcp-hub", "agent-engine", "workflow-worker"]
        monkeypatch.setenv("NEXUS_APPROVAL_SERVICES", "mcp-hub, workflow-worker")
        monkeypatch.setenv("NEXUS_APPROVAL_READERS", "agent-engine,")
        configured = Settings(environment="test")
        assert configured.approval_services == ["mcp-hub", "workflow-worker"]
        assert configured.approval_readers == ["agent-engine"]

    def test_database_url_must_be_postgres(self) -> None:
        settings = Settings(environment="test", database_url="mysql://u:p@h/db")
        with pytest.raises(ConfigurationError):
            _ = settings.database


class TestHttpBehavior:
    def test_valid_correlation_id_is_echoed(self, api: APIClient) -> None:
        response = api.get("/health/live", HTTP_X_REQUEST_ID="trace-abc.123")
        assert response["X-Request-ID"] == "trace-abc.123"

    def test_invalid_correlation_id_is_replaced(self, api: APIClient) -> None:
        response = api.get("/health/live", HTTP_X_REQUEST_ID="bad id with spaces")
        generated = uuid.UUID(response["X-Request-ID"])
        assert generated.version == 7

    @pytest.mark.django_db
    def test_problem_details_include_correlation_id(self, api: APIClient) -> None:
        response = api.get("/api/v1/users/me", HTTP_X_REQUEST_ID="corr-1")
        problem = response.json()
        assert problem["correlation_id"] == "corr-1"
        assert problem["type"] == "urn:nexus:problem:not_authenticated"
        assert problem["instance"] == "/api/v1/users/me"

    def test_oversized_requests_are_rejected_early(self, api: APIClient) -> None:
        response = api.post(
            "/api/v1/auth/login", data="x" * 2_000_000, content_type="application/json"
        )
        assert response.status_code == 413
        assert response.json()["code"] == "payload_too_large"

    @pytest.mark.django_db
    def test_unknown_routes_return_404(self, api: APIClient) -> None:
        assert api.get("/api/v1/does-not-exist").status_code == 404

    def test_security_headers(self, api: APIClient) -> None:
        response = api.get("/health/live")
        assert response["X-Content-Type-Options"] == "nosniff"
        assert response["X-Frame-Options"] == "DENY"
        assert response["Referrer-Policy"] == "no-referrer"

    def test_client_ip_honours_only_trusted_proxies(self, monkeypatch: pytest.MonkeyPatch) -> None:
        factory = RequestFactory()
        request = factory.get(
            "/", REMOTE_ADDR="10.0.0.2", HTTP_X_FORWARDED_FOR="1.1.1.1, 198.51.100.4"
        )
        assert get_client_ip(request) == "10.0.0.2"
        from nexus_control.config import get_settings

        trusted = get_settings().model_copy(update={"trusted_proxy_count": 1})
        monkeypatch.setattr("nexus_control.common.network.get_settings", lambda: trusted)
        assert get_client_ip(request) == "198.51.100.4"


@pytest.mark.django_db
class TestHealth:
    def test_liveness_and_readiness(self, api: APIClient) -> None:
        assert api.get("/health/live").json() == {"status": "up"}
        ready = api.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["components"]["database"]["status"] == "up"

    def test_system_health_requires_authentication(
        self, api: APIClient, login: Any, make_user: Any
    ) -> None:
        assert api.get("/api/v1/system/health").status_code == 401
        body = login(make_user()).client.get("/api/v1/system/health").json()
        assert body["status"] == "up"
        assert set(body["components"]) == {"database", "cache"}


def test_uuid7_is_time_ordered_and_versioned() -> None:
    values = [uuid7() for _ in range(2000)]
    assert values == sorted(values)
    assert len(set(values)) == len(values)
    assert all(value.version == 7 and value.variant == uuid.RFC_4122 for value in values)
    assert abs(uuid7_timestamp_ms(values[0]) - uuid7_timestamp_ms(values[-1])) < 5000


def test_sanitize_bounds_and_redacts() -> None:
    value = sanitize(
        {
            "token": "t",
            "items": list(range(150)),
            "deep": {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}},
        }
    )
    assert value["token"] == "[REDACTED]"
    assert len(value["items"]) == 101
    assert value["items"][-1] == "[TRUNCATED]"
    assert "[TRUNCATED]" in str(value["deep"])


@pytest.mark.django_db
def test_openapi_schema_is_valid_and_warning_free(tmp_path: Path) -> None:
    output = tmp_path / "schema.yaml"
    call_command("spectacular", "--validate", "--fail-on-warn", "--file", str(output))
    schema = output.read_text()
    assert "/api/v1/auth/login" in schema
    assert "/api/v1/organizations/{organization_id}/audit-events" in schema


@pytest.mark.django_db
def test_api_docs_are_served(api: APIClient) -> None:
    assert api.get("/api/v1/docs").status_code == 200
    assert api.get("/api/v1/schema").status_code == 200
