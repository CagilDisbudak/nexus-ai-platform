"""Chat completions through the real gateway stack (deterministic provider, real PostgreSQL)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from nexus_gateway.models import OutboxEvent, UsageRecord
from nexus_gateway.providers import deterministic
from nexus_gateway.service import GatewayState
from tests.conftest import (
    FakeAuthorizer,
    Tenant,
    add_principal,
    auth,
    chat,
    create_model,
    create_provider,
    parse_sse,
)

pytestmark = pytest.mark.anyio


async def _usage(state: GatewayState) -> list[UsageRecord]:
    async with state.sessions() as session:
        return list(
            (await session.execute(select(UsageRecord).order_by(UsageRecord.created_at))).scalars()
        )


async def _outbox_actions(state: GatewayState) -> list[str]:
    async with state.sessions() as session:
        return [e.payload["action"] for e in (await session.execute(select(OutboxEvent))).scalars()]


async def test_completion_records_usage_and_cost(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant, name="Local sim")
    await create_model(
        client,
        tenant,
        provider["id"],
        "echo",
        input_cost_per_million="1.5",
        output_cost_per_million="3",
    )
    body = (await chat(client, tenant, model="echo")).json()
    nexus = body["nexus"]
    assert nexus["simulated"] is True
    assert (
        nexus["cost"]["basis"] == "operational_estimate"
    )  # local provider: never presented as a provider charge
    assert nexus["route"] == [
        {
            "model": "echo",
            "provider_kind": "deterministic",
            "outcome": "success",
            "tries": 1,
            "detail": None,
        }
    ]
    [record] = await _usage(state)
    assert record.status == "success"
    assert record.simulated
    assert record.input_tokens == body["usage"]["prompt_tokens"] > 0
    assert str(record.cost_usd) == nexus["cost"]["amount_usd"]
    assert record.user_id == tenant.admin_user_id


async def test_streaming_emits_route_chunks_usage_and_done(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant, settings={"chunk_delay_ms": 0})
    await create_model(client, tenant, provider["id"], "echo")
    response = await chat(client, tenant, model="echo", stream=True)
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    names = [name for name, _ in events]
    assert names[0] == "nexus.route"
    assert names[-2:] == ["nexus.usage", "message"]
    assert events[-1][1] == "[DONE]"
    chunks = [data for name, data in events if name == "message" and data != "[DONE]"]
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
    assert text.startswith("[Simulated]")
    usage = dict(events)["nexus.usage"]
    assert usage["status"] == "success"
    assert usage["time_to_first_token_ms"] is not None
    [record] = await _usage(state)
    assert record.streamed
    assert record.time_to_first_token_ms is not None


async def test_retries_with_backoff_then_succeeds(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    provider = await create_provider(
        client,
        tenant,
        settings={"failure_mode": "first_n", "failure_count": 2, "failure_error": "rate_limit"},
    )
    await create_model(client, tenant, provider["id"], "echo", max_retries=2)
    body = (await chat(client, tenant, model="echo")).json()
    assert body["nexus"]["route"][0]["tries"] == 3


async def test_fallback_circuit_opening_and_half_open_recovery(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    """DEMO-005 core: outage → retries → circuit opens → approved fallback → recovery."""
    flaky = await create_provider(
        client,
        tenant,
        name="Flaky",
        settings={
            "failure_mode": "always",
            "failure_error": "unavailable",
            "circuit_failure_threshold": 2,
        },
    )
    stable = await create_provider(client, tenant, name="Stable")
    await create_model(client, tenant, flaky["id"], "primary", max_retries=0, priority=1)
    await create_model(client, tenant, stable["id"], "backup", priority=2)

    outcomes = []
    for _ in range(3):
        body = (await chat(client, tenant, model="primary", fallbacks=["backup"])).json()
        assert body["model"] == "backup"
        assert body["nexus"]["fallback_from"] == "primary"
        outcomes.append(body["nexus"]["route"][0]["outcome"])
    assert outcomes == ["unavailable", "unavailable", "circuit_open"]
    providers = (
        await client.get(
            f"/api/v1/organizations/{tenant.organization_id}/model-providers",
            headers=auth(tenant.admin_token),
        )
    ).json()
    assert next(p for p in providers if p["name"] == "Flaky")["circuit"]["state"] == "open"

    # The provider recovers; after the reset timeout one half-open trial succeeds and closes the circuit.
    await client.patch(
        f"/api/v1/organizations/{tenant.organization_id}/model-providers/{flaky['id']}",
        json={"settings": {"failure_mode": "none", "circuit_failure_threshold": 2}},
        headers=auth(tenant.admin_token),
    )
    breaker = state.breakers.get(flaky["id"])
    assert breaker.opened_at is not None
    breaker.opened_at -= 60
    body = (await chat(client, tenant, model="primary", fallbacks=["backup"])).json()
    assert body["model"] == "primary"
    assert body["nexus"]["fallback_from"] is None
    assert breaker.state.value == "closed"
    records = await _usage(state)
    assert [r.fallback_from for r in records] == ["primary", "primary", "primary", None]


async def test_no_fallback_for_client_errors_and_503_when_all_circuits_open(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    provider = await create_provider(
        client,
        tenant,
        settings={
            "failure_mode": "always",
            "failure_error": "timeout",
            "circuit_failure_threshold": 1,
        },
    )
    await create_model(client, tenant, provider["id"], "only", max_retries=0)
    first = await chat(client, tenant, model="only")
    assert first.status_code == 502
    assert first.json()["code"] == "provider_timeout"
    second = await chat(client, tenant, model="only")
    assert second.status_code == 503
    assert second.json()["code"] == "providers_unavailable"
    assert second.headers["retry-after"] == "10"
    assert [r.status for r in await _usage(state)] == ["error", "error"]


async def test_budget_is_enforced_before_the_provider_is_called(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant)
    await create_model(
        client,
        tenant,
        provider["id"],
        "priced",
        input_cost_per_million="1000",
        output_cost_per_million="1000",
    )
    created = await client.post(
        f"/api/v1/organizations/{tenant.organization_id}/budgets",
        json={"scope": "organization", "period": "monthly", "limit_usd": "0.01"},
        headers=auth(tenant.admin_token),
    )
    assert created.status_code == 201
    response = await chat(client, tenant, model="priced", max_tokens=1000)
    assert response.status_code == 402
    assert response.json()["code"] == "budget_exceeded"
    assert deterministic._calls[provider["id"]] == 0
    assert "llm.request.denied" in await _outbox_actions(state)
    budgets = (
        await client.get(
            f"/api/v1/organizations/{tenant.organization_id}/budgets",
            headers=auth(tenant.admin_token),
        )
    ).json()
    assert budgets[0]["reserved_usd"] == "0E-8" or float(budgets[0]["reserved_usd"]) == 0


async def test_data_classification_is_enforced(
    client: httpx.AsyncClient, state: GatewayState, tenant: Tenant
) -> None:
    external = await create_provider(
        client,
        tenant,
        name="External",
        kind="openai_compatible",
        base_url="http://10.20.30.40/v1",
        max_data_classification="internal",
    )
    local = await create_provider(client, tenant, name="Local")
    await create_model(
        client, tenant, external["id"], "external-model", provider_model="gpt-like", priority=1
    )
    await create_model(client, tenant, local["id"], "local-model", priority=2)

    denied = await chat(
        client, tenant, workspace_id=tenant.restricted_workspace_id, model="external-model"
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "data_classification_violation"
    routed = (await chat(client, tenant, workspace_id=tenant.restricted_workspace_id)).json()
    assert (
        routed["model"] == "local-model"
    )  # the external model is never a candidate, even by priority
    listed = await client.get(
        "/api/v1/llm/models",
        params={"workspace_id": str(tenant.restricted_workspace_id)},
        headers=auth(tenant.admin_token),
    )
    assert [m["alias"] for m in listed.json()] == ["local-model"]
    assert "llm.request.denied" in await _outbox_actions(state)


async def test_tool_calls_and_structured_output(client: httpx.AsyncClient, tenant: Tenant) -> None:
    provider = await create_provider(client, tenant)
    await create_model(
        client,
        tenant,
        provider["id"],
        "capable",
        supports_tools=True,
        supports_structured_output=True,
    )
    await create_model(
        client,
        tenant,
        provider["id"],
        "basic",
        supports_tools=False,
        supports_structured_output=False,
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_limit",
                "parameters": {"type": "object", "properties": {"account": {"type": "string"}}},
            },
        }
    ]
    called = (await chat(client, tenant, model="capable", tools=tools)).json()
    assert called["choices"][0]["finish_reason"] == "tool_calls"
    assert called["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "get_limit"
    schema = {
        "type": "object",
        "properties": {"daily_limit": {"type": "integer"}},
        "required": ["daily_limit"],
    }
    structured = (
        await chat(
            client,
            tenant,
            model="capable",
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "limit", "schema": schema},
            },
        )
    ).json()
    assert json.loads(structured["choices"][0]["message"]["content"]) == {"daily_limit": 1}
    unsupported = await chat(client, tenant, model="basic", tools=tools)
    assert unsupported.status_code == 422
    assert unsupported.json()["code"] == "model_not_eligible"


async def test_context_window_is_respected(client: httpx.AsyncClient, tenant: Tenant) -> None:
    provider = await create_provider(client, tenant)
    await create_model(client, tenant, provider["id"], "tiny", context_window=300)
    long_message = "limit " * 400
    response = await chat(
        client,
        tenant,
        model="tiny",
        messages=[{"role": "user", "content": long_message}],
        max_tokens=100,
    )
    assert response.status_code == 400
    assert response.json()["code"] == "context_window_exceeded"


async def test_authorization_and_isolation(
    client: httpx.AsyncClient, state: GatewayState, authorizer: FakeAuthorizer, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant)
    await create_model(client, tenant, provider["id"], "echo")
    viewer, _ = add_principal(
        authorizer,
        organization_id=tenant.organization_id,
        workspaces={tenant.workspace_id: "internal"},
        permissions=frozenset({"model:read"}),
    )
    payload = {
        "workspace_id": str(tenant.workspace_id),
        "messages": [{"role": "user", "content": "hi"}],
    }
    denied = await client.post("/api/v1/llm/chat/completions", json=payload, headers=auth(viewer))
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Missing permission: model:invoke."
    assert "authorization.denied" in await _outbox_actions(state)

    outsider, _ = add_principal(
        authorizer, organization_id=uuid.uuid4(), workspaces={uuid.uuid4(): "internal"}
    )
    foreign = await client.post(
        "/api/v1/llm/chat/completions", json=payload, headers=auth(outsider)
    )
    assert foreign.status_code == 404
    assert (await client.post("/api/v1/llm/chat/completions", json=payload)).status_code == 401
    missing_ws = await client.post(
        "/api/v1/llm/chat/completions",
        json={"messages": payload["messages"]},
        headers=auth(tenant.admin_token),
    )
    assert missing_ws.status_code == 400


async def test_api_key_principals_and_header_workspace(
    client: httpx.AsyncClient, state: GatewayState, authorizer: FakeAuthorizer, tenant: Tenant
) -> None:
    provider = await create_provider(client, tenant)
    await create_model(client, tenant, provider["id"], "echo")
    key, _ = add_principal(
        authorizer,
        organization_id=tenant.organization_id,
        workspaces={tenant.workspace_id: "internal"},
        permissions=frozenset({"model:invoke"}),
        api_key=True,
    )
    response = await client.post(
        "/api/v1/llm/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"X-API-Key": key, "X-Nexus-Workspace": str(tenant.workspace_id)},
    )
    assert response.status_code == 200, response.text
    [record] = await _usage(state)
    assert record.api_key_id is not None


async def test_usage_listing_and_summary(client: httpx.AsyncClient, tenant: Tenant) -> None:
    provider = await create_provider(client, tenant)
    await create_model(
        client,
        tenant,
        provider["id"],
        "echo",
        input_cost_per_million="2",
        output_cost_per_million="2",
    )
    for _ in range(3):
        await chat(client, tenant, model="echo")
    base = f"/api/v1/organizations/{tenant.organization_id}/llm-usage"
    page = (await client.get(base, params={"limit": 2}, headers=auth(tenant.admin_token))).json()
    assert page["count"] == 3
    assert len(page["results"]) == 2
    summary = (await client.get(f"{base}/summary", headers=auth(tenant.admin_token))).json()
    assert summary["totals"]["requests"] == 3
    assert float(summary["totals"]["cost_usd"]) == 0  # no provider charges
    assert float(summary["totals"]["estimated_cost_usd"]) > 0  # local operational estimate
    assert summary["by_model"][0]["key"] == "echo"
    assert len(summary["by_day"]) == 1


async def test_invalid_requests_return_problem_details(
    client: httpx.AsyncClient, tenant: Tenant
) -> None:
    response = await chat(
        client, tenant, model="echo", max_tokens=0, response_format={"type": "xml"}
    )
    problem: dict[str, Any] = response.json()
    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert {e["field"] for e in problem["errors"]} >= {"max_tokens", "response_format"}
    assert problem["correlation_id"]
