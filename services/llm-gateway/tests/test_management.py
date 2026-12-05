"""Provider, model, budget, and health management APIs; audit outbox delivery."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text

from nexus_common.ids import uuid7
from nexus_gateway.audit import OutboxRelay, enqueue_audit_event
from nexus_gateway.models import OutboxEvent, Provider, UsageRecord
from nexus_gateway.service import GatewayState
from tests.conftest import (
    FakeAuthorizer,
    Tenant,
    add_principal,
    auth,
    chat,
    create_model,
    create_provider,
)

pytestmark = pytest.mark.anyio


def _base(tenant: Tenant) -> str:
    return f"/api/v1/organizations/{tenant.organization_id}"


async def test_credentials_are_encrypted_never_returned_and_never_audited(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    secret = "sk-test-very-secret-credential-9876"
    created = await create_provider(
        client,
        tenant,
        name="Corp OpenAI-compatible",
        kind="openai_compatible",
        base_url="http://10.1.2.3/v1",
        api_key=secret,
    )
    assert created["has_credential"] is True
    assert created["credential_hint"] == "…9876"
    assert secret not in json.dumps(created)
    async with state.sessions() as session:
        stored = (await session.execute(select(Provider))).scalar_one()
        events = [e.payload for e in (await session.execute(select(OutboxEvent))).scalars()]
    assert stored.credential_ciphertext is not None
    assert secret not in stored.credential_ciphertext
    assert secret not in json.dumps(events)
    assert events[0]["action"] == "model_provider.created"
    assert events[0]["metadata"]["key_configured"] is True

    url = f"{_base(tenant)}/model-providers/{created['id']}"
    replaced = (
        await client.patch(
            url, json={"api_key": "sk-new-credential-1111"}, headers=auth(tenant.admin_token)
        )
    ).json()
    assert replaced["credential_hint"] == "…1111"
    cleared = (
        await client.patch(url, json={"clear_api_key": True}, headers=auth(tenant.admin_token))
    ).json()
    assert cleared["has_credential"] is False


async def test_provider_validation_and_ssrf_protection(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    url = f"{_base(tenant)}/model-providers"
    headers = auth(tenant.admin_token)
    metadata = await client.post(
        url,
        json={
            "name": "x",
            "kind": "openai_compatible",
            "base_url": "http://169.254.169.254/latest",
        },
        headers=headers,
    )
    assert metadata.status_code == 400
    assert metadata.json()["code"] == "provider_url_not_allowed"
    missing = await client.post(
        url, json={"name": "y", "kind": "openai_compatible"}, headers=headers
    )
    assert missing.status_code == 400
    bad_settings = await client.post(
        url,
        json={"name": "z", "kind": "deterministic", "settings": {"shell": "rm -rf"}},
        headers=headers,
    )
    assert bad_settings.status_code == 400
    lm_studio = await create_provider(client, tenant, name="LM Studio", kind="lm_studio")
    assert lm_studio["base_url"] == "http://host.docker.internal:1234/v1"
    assert lm_studio["is_local"] is True
    assert lm_studio["max_data_classification"] == "restricted"
    duplicate = await client.post(
        url, json={"name": "LM Studio", "kind": "deterministic"}, headers=headers
    )
    assert duplicate.status_code == 409


async def test_permissions_and_tenant_isolation(
    client: httpx.AsyncClient, authorizer: FakeAuthorizer, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant)
    reader, _ = add_principal(
        authorizer,
        organization_id=tenant.organization_id,
        workspaces={},
        permissions=frozenset({"model:read"}),
    )
    assert (
        await client.get(f"{_base(tenant)}/model-providers", headers=auth(reader))
    ).status_code == 200
    forbidden = await client.post(
        f"{_base(tenant)}/model-providers",
        json={"name": "n", "kind": "deterministic"},
        headers=auth(reader),
    )
    assert forbidden.status_code == 403
    assert (await client.get(f"{_base(tenant)}/llm-usage", headers=auth(reader))).status_code == 403

    other_org_admin, _ = add_principal(authorizer, organization_id=uuid.uuid4(), workspaces={})
    assert (
        await client.get(
            f"{_base(tenant)}/model-providers/{provider['id']}", headers=auth(other_org_admin)
        )
    ).status_code == 404
    # A valid principal of another organization cannot reach this provider through its own organization either.
    other_base = f"/api/v1/organizations/{authorizer.principals[other_org_admin].organization_id}"
    assert (
        await client.get(
            f"{other_base}/model-providers/{provider['id']}", headers=auth(other_org_admin)
        )
    ).status_code == 404


async def test_catalog_capability_detection_for_cloud_models(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    provider = await create_provider(
        client, tenant, name="OpenAI", kind="openai", api_key="sk-placeholder-key-0000"
    )
    assert (
        provider["verified_integration"] is False
    )  # cloud integrations are configured but not live-verified
    model = await create_model(
        client, tenant, provider["id"], "gpt-mini", provider_model="gpt-4o-mini"
    )
    assert model["supports_tools"] is True
    assert model["context_window"] >= 128000
    assert float(model["input_cost_per_million"]) > 0
    assert model["cost_basis"] == "provider_price"


async def test_discovery_test_and_cascade_delete(client: httpx.AsyncClient, tenant: Tenant) -> None:
    provider = await create_provider(client, tenant)
    base = f"{_base(tenant)}/model-providers/{provider['id']}"
    discovered = (await client.get(f"{base}/discover", headers=auth(tenant.admin_token))).json()
    assert [m["provider_model"] for m in discovered] == ["echo-1"]
    assert discovered[0]["already_configured"] is False
    tested = (await client.post(f"{base}/test", headers=auth(tenant.admin_token))).json()
    assert tested["reachable"] is True
    await create_model(client, tenant, provider["id"], "echo")
    assert (await client.delete(base, headers=auth(tenant.admin_token))).status_code == 204
    assert (
        await client.get(f"{_base(tenant)}/models", headers=auth(tenant.admin_token))
    ).json() == []


async def test_budget_crud_and_validation(client: httpx.AsyncClient, tenant: Tenant) -> None:
    url = f"{_base(tenant)}/budgets"
    headers = auth(tenant.admin_token)
    assert (
        await client.post(
            url, json={"scope": "user", "period": "daily", "limit_usd": "5"}, headers=headers
        )
    ).status_code == 400
    created = await client.post(
        url,
        json={"scope": "organization", "period": "monthly", "limit_usd": "25.50"},
        headers=headers,
    )
    assert created.status_code == 201
    budget = created.json()
    assert float(budget["remaining_usd"]) == 25.5
    assert (
        await client.post(
            url,
            json={"scope": "organization", "period": "monthly", "limit_usd": "1"},
            headers=headers,
        )
    ).status_code == 409
    updated = (
        await client.patch(f"{url}/{budget['id']}", json={"limit_usd": "10"}, headers=headers)
    ).json()
    assert float(updated["limit_usd"]) == 10
    assert (await client.delete(f"{url}/{budget['id']}", headers=headers)).status_code == 204


async def test_model_health_reports_circuit_state(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    provider = await create_provider(
        client,
        tenant,
        name="Down",
        settings={
            "failure_mode": "always",
            "failure_error": "unavailable",
            "circuit_failure_threshold": 1,
        },
    )
    await create_model(client, tenant, provider["id"], "down", max_retries=0)
    await chat(client, tenant, model="down")
    health = (
        await client.get(f"{_base(tenant)}/model-health", headers=auth(tenant.admin_token))
    ).json()
    assert health["providers"][0]["circuit"]["state"] == "open"
    assert health["models"][0]["errors"] == 1


async def test_outbox_relay_delivers_once_and_backs_off_on_failure(
    state: GatewayState, tenant: Tenant, authorizer: FakeAuthorizer
) -> None:
    received: list[dict[str, object]] = []
    healthy = {"value": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if not healthy["value"]:
            return httpx.Response(503)
        received.extend(json.loads(request.content)["events"])
        return httpx.Response(200, json={"accepted": 1, "duplicates": 0})

    auth_context = await authorizer.authorize(
        tenant.admin_token, organization_id=tenant.organization_id, workspace_id=None
    )
    async with state.sessions() as session, session.begin():
        enqueue_audit_event(
            session,
            action="model.created",
            auth=auth_context,
            organization_id=tenant.organization_id,
            metadata={"token": "x"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        relay = OutboxRelay(
            state.sessions,
            http,
            control_plane_url="http://control-plane",
            service_token="t" * 40,
            poll_seconds=1,
        )
        assert await relay.relay_once() == 0
        async with state.sessions() as session:
            event = (await session.execute(select(OutboxEvent))).scalar_one()
        assert event.attempts == 1
        assert event.published_at is None
        assert event.next_attempt_at > datetime.now(UTC)

        healthy["value"] = True
        async with state.sessions() as session, session.begin():
            await session.execute(
                text("UPDATE outbox_events SET next_attempt_at = now() - interval '1 second'")
            )
        assert await relay.relay_once() == 1
        assert await relay.relay_once() == 0
    assert len(received) == 1
    assert received[0]["action"] == "model.created"
    assert received[0]["metadata"] == {"token": "[REDACTED]"}
    assert received[0]["actor"]["type"] == "user"


async def test_patch_null_clears_only_clearable_fields(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    base, headers = _base(tenant), auth(tenant.admin_token)
    provider = await create_provider(client, tenant)
    model = await create_model(
        client, tenant, provider["id"], "tuned", rpm_limit=60, default_reasoning_effort="low"
    )
    await create_model(client, tenant, provider["id"], "trial", approved=False)

    cleared = await client.patch(
        f"{base}/models/{model['id']}",
        json={"rpm_limit": None, "default_reasoning_effort": None},
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["rpm_limit"] is None
    assert cleared.json()["default_reasoning_effort"] is None
    # null is an error, not a silent no-op, for fields that always need a value.
    rejected = await client.patch(
        f"{base}/models/{model['id']}", json={"priority": None}, headers=headers
    )
    assert rejected.status_code == 400
    assert [error["field"] for error in rejected.json()["errors"]] == ["priority"]

    cloud = await create_provider(
        client, tenant, kind="openai", base_url="https://llm-proxy.example.invalid/v1"
    )
    assert cloud["base_url"] == "https://llm-proxy.example.invalid/v1"
    reset = await client.patch(
        f"{base}/model-providers/{cloud['id']}", json={"base_url": None}, headers=headers
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["base_url"] is None  # back to OpenAI's default endpoint
    for body in ({"name": None}, {"name": "   "}, {"settings": None}):
        response = await client.patch(
            f"{base}/model-providers/{cloud['id']}", json=body, headers=headers
        )
        assert response.status_code == 400, body

    budget = await client.post(
        f"{base}/budgets",
        json={"scope": "organization", "period": "monthly", "limit_usd": "5"},
        headers=headers,
    )
    no_limit = await client.patch(
        f"{base}/budgets/{budget.json()['id']}", json={"limit_usd": None}, headers=headers
    )
    assert no_limit.status_code == 400
    assert [error["field"] for error in no_limit.json()["errors"]] == ["limit_usd"]

    catalog = await client.get(
        "/api/v1/llm/models", params={"workspace_id": str(tenant.workspace_id)}, headers=headers
    )
    assert {m["alias"]: m["approved"] for m in catalog.json()} == {"tuned": True, "trial": False}


async def test_usage_days_filter_and_utc_day_buckets(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    moments = [
        now - timedelta(days=10),
        midnight - timedelta(minutes=30),
        midnight + timedelta(minutes=30),
    ]
    async with state.sessions() as session, session.begin():
        for moment in moments:
            session.add(
                UsageRecord(
                    id=uuid7(),
                    organization_id=tenant.organization_id,
                    workspace_id=tenant.workspace_id,
                    user_id=tenant.admin_user_id,
                    status="success",
                    created_at=moment,
                )
            )
    base, headers = f"{_base(tenant)}/llm-usage", auth(tenant.admin_token)
    assert (await client.get(base, headers=headers)).json()["count"] == 3
    assert (await client.get(base, params={"days": 7}, headers=headers)).json()["count"] == 2

    # A database whose default time zone is not UTC must not move requests to another day: at
    # America/New_York both records around UTC midnight would fall on the same local day.
    engine = state.sessions.kw["bind"]
    async with state.sessions() as session:
        database = (await session.execute(text("SELECT current_database()"))).scalar_one()
    async with state.sessions() as session, session.begin():
        await session.execute(
            text(f"ALTER DATABASE \"{database}\" SET timezone TO 'America/New_York'")
        )
    await engine.dispose()  # new connections pick up the database default
    try:
        async with state.sessions() as session:
            assert (await session.execute(text("SHOW timezone"))).scalar_one() == "UTC"
        summary = (await client.get(f"{base}/summary", params={"days": 30}, headers=headers)).json()
    finally:
        async with state.sessions() as session, session.begin():
            await session.execute(text(f'ALTER DATABASE "{database}" RESET timezone'))
        await engine.dispose()
    assert [bucket["key"] for bucket in summary["by_day"]] == [
        moment.date().isoformat() for moment in moments
    ]
    assert [bucket["requests"] for bucket in summary["by_day"]] == [1, 1, 1]
