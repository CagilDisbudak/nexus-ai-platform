"""The real control-plane authorizer: request contract, TTL cache, error mapping, fail-closed behavior."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from nexus_gateway.config import ConfigurationError, Settings
from nexus_service.authz import ControlPlaneAuthorizer
from nexus_service.errors import ProblemError

pytestmark = pytest.mark.anyio
ORG, WORKSPACE, USER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
DECISION = {
    "principal": {
        "type": "user",
        "user_id": str(USER),
        "email": "ada@example.com",
        "display_name": "Ada",
        "api_key_id": None,
        "api_key_prefix": None,
        "session_id": str(uuid.uuid4()),
    },
    "organization": {"id": str(ORG), "slug": "acme"},
    "workspace": {"id": str(WORKSPACE), "slug": "default", "data_classification": "confidential"},
    "permissions": ["model:invoke", "organization:read"],
}


def _authorizer(
    handler: httpx.MockTransport, ttl: float = 30.0
) -> tuple[ControlPlaneAuthorizer, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=handler)
    return ControlPlaneAuthorizer(
        client, base_url="http://control-plane:8000", service_token="s" * 40, ttl_seconds=ttl
    ), client


async def test_contract_and_cache() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=DECISION)

    authorizer, client = _authorizer(httpx.MockTransport(handle))
    async with client:
        first = await authorizer.authorize(
            "user-token", organization_id=ORG, workspace_id=WORKSPACE
        )
        second = await authorizer.authorize(
            "user-token", organization_id=ORG, workspace_id=WORKSPACE
        )
    assert first == second
    assert len(seen) == 1  # cached within the TTL
    request = seen[0]
    assert request.url.path == "/internal/v1/authorize"
    assert request.headers["authorization"] == "Bearer " + "s" * 40
    assert json.loads(request.content) == {
        "token": "user-token",
        "organization_id": str(ORG),
        "workspace_id": str(WORKSPACE),
    }
    assert first.data_classification == "confidential"
    assert first.has("model:invoke")
    assert first.actor() == {"type": "user", "id": str(USER), "label": "ada@example.com"}


async def test_zero_ttl_disables_caching() -> None:
    calls = {"n": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=DECISION)

    authorizer, client = _authorizer(httpx.MockTransport(handle), ttl=0)
    async with client:
        for _ in range(3):
            await authorizer.authorize("t", organization_id=ORG, workspace_id=None)
    assert calls["n"] == 3


@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_code"),
    [
        (
            401,
            {"code": "session_revoked", "detail": "The session is no longer valid."},
            401,
            "session_revoked",
        ),
        (404, {"code": "not_found"}, 404, "not_found"),
        (400, {"code": "validation_error"}, 400, "validation_error"),
        (403, {"code": "not_authenticated"}, 503, "authorization_unavailable"),
        (500, {"code": "internal_error"}, 503, "authorization_unavailable"),
    ],
)
async def test_error_mapping(
    status: int, body: dict[str, str], expected_status: int, expected_code: str
) -> None:
    authorizer, client = _authorizer(
        httpx.MockTransport(lambda _request: httpx.Response(status, json=body))
    )
    async with client:
        with pytest.raises(ProblemError) as error:
            await authorizer.authorize("t", organization_id=ORG, workspace_id=None)
    assert (error.value.status, error.value.code) == (expected_status, expected_code)


async def test_unreachable_control_plane_fails_closed() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    authorizer, client = _authorizer(httpx.MockTransport(handle))
    async with client:
        with pytest.raises(ProblemError) as error:
            await authorizer.authorize("t", organization_id=ORG, workspace_id=None)
    assert error.value.status == 503


def test_configuration_validation() -> None:
    with pytest.raises(ConfigurationError) as error:
        Settings(
            environment="development", database_url=None, encryption_key=None, service_token=None
        )
    assert "NEXUS_GATEWAY_ENCRYPTION_KEY" in str(error.value)
    with pytest.raises(ConfigurationError):
        Settings(environment="test", encryption_key="not-a-valid-key")
    hex_key = "ab" * 32
    valid = Settings(
        environment="production",
        database_url="postgresql://gw:pw@db:5432/nexus_gateway",
        encryption_key=hex_key,
        service_token="t" * 48,
    )
    assert valid.encryption_key_bytes == bytes.fromhex(hex_key)
    assert valid.async_database_url.startswith("postgresql+psycopg://")
    with pytest.raises(ConfigurationError):
        Settings(
            environment="production",
            database_url="postgresql://x/y",
            encryption_key=hex_key,
            service_token="t" * 48,
            allow_loopback_providers=True,
        )


async def test_feature_flags_contract_cache_and_fail_closed() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params["key"] == "broken":
            return httpx.Response(500)
        return httpx.Response(200, json={"key": request.url.params["key"], "enabled": False})

    authorizer, client = _authorizer(httpx.MockTransport(handle))
    async with client:
        assert await authorizer.feature_enabled(ORG, WORKSPACE, "evaluations") is False
        assert await authorizer.feature_enabled(ORG, WORKSPACE, "evaluations") is False
        with pytest.raises(ProblemError) as raised:
            await authorizer.feature_enabled(ORG, None, "broken")
    assert raised.value.status == 503
    assert len(seen) == 2  # the first answer was cached
    assert seen[0].url.path == "/internal/v1/feature-flags"
    assert dict(seen[0].url.params) == {
        "organization_id": str(ORG),
        "workspace_id": str(WORKSPACE),
        "key": "evaluations",
    }
    assert "workspace_id" not in seen[1].url.params
    assert seen[0].headers["authorization"] == "Bearer " + "s" * 40
