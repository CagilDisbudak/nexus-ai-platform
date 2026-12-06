"""Long-term memory: approval before use, no personal data, recall, export, expiry, isolation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from nexus_agents.main import sweep
from nexus_agents.models import MemoryRecord
from nexus_agents.tools import find_pii
from tests.conftest import Env, Tenant, call, create_agent, detail, make_tenant, reply, submit

pytestmark = pytest.mark.anyio


async def _memories(env: Env, tenant: Tenant, **params: str) -> list[dict]:  # type: ignore[type-arg]
    response = await env.client.get(
        "/api/v1/agents/memory",
        params={"workspace_id": str(tenant.workspace_id), **params},
        headers=tenant.headers,
    )
    return list(response.json()["results"])


async def test_agent_proposals_need_approval_before_recall(env: Env, tenant: Tenant) -> None:
    await create_agent(env, tenant, "learner", tools=["propose_memory", "recall_memory"])
    proposals = iter(
        [
            reply(
                "Proposing.",
                [
                    call(
                        "propose_memory",
                        {
                            "content": "Refund questions should cite the refund policy v2.",
                            "kind": "insight",
                        },
                    )
                ],
            ),
            reply(
                "Proposing personal data.",
                [
                    call(
                        "propose_memory",
                        {"content": "Customer jane@example.com called.", "kind": "summary"},
                    )
                ],
            ),
            reply("Done."),
        ]
    )
    env.gateway.responder = lambda _body: next(proposals)
    execution = (await submit(env, tenant, "learner", "Learn")).json()
    assert await env.run(execution["id"]) == "COMPLETED"
    results = [
        t["result"] for t in (await detail(env, tenant, execution["id"]))["tool_invocations"]
    ]
    assert results[0]["accepted"] is True
    assert results[1]["accepted"] is False
    assert "personal data" in results[1]["reason"]
    pending = await _memories(env, tenant, status="pending")
    assert [m["content"] for m in pending] == ["Refund questions should cite the refund policy v2."]
    assert pending[0]["source"] == "agent"
    assert pending[0]["source_execution_id"] == execution["id"]

    async def recall() -> list:  # type: ignore[type-arg]
        steps = iter(
            [reply("Recall.", [call("recall_memory", {"query": "refund policy"})]), reply("ok")]
        )
        env.gateway.responder = lambda _body: next(steps)
        run = (await submit(env, tenant, "learner", "Recall")).json()
        await env.run(run["id"])
        return (await detail(env, tenant, run["id"]))["tool_invocations"][0]["result"]["memories"]

    assert await recall() == []  # pending memories are never used
    reviewed = await env.client.post(
        f"/api/v1/agents/memory/{pending[0]['id']}/review",
        json={"decision": "approve"},
        headers=tenant.headers,
    )
    assert reviewed.json()["status"] == "approved"
    assert await recall() == [
        {"kind": "insight", "content": "Refund questions should cite the refund policy v2."}
    ]
    again = await env.client.post(
        f"/api/v1/agents/memory/{pending[0]['id']}/review",
        json={"decision": "reject"},
        headers=tenant.headers,
    )
    assert again.status_code == 409


async def test_manual_memory_export_expiry_and_isolation(env: Env, tenant: Tenant) -> None:
    created = await env.client.post(
        "/api/v1/agents/memory",
        json={
            "workspace_id": str(tenant.workspace_id),
            "content": "Prefer concise answers.",
            "kind": "preference",
        },
        headers=tenant.headers,
    )
    assert created.status_code == 201
    assert created.json()["status"] == "approved"
    duplicate = await env.client.post(
        "/api/v1/agents/memory",
        json={
            "workspace_id": str(tenant.workspace_id),
            "content": "Prefer  concise answers.",
            "kind": "preference",
        },
        headers=tenant.headers,
    )
    assert duplicate.status_code == 200  # deduplicated
    pii = await env.client.post(
        "/api/v1/agents/memory",
        json={
            "workspace_id": str(tenant.workspace_id),
            "content": "Call +49 170 1234567",
            "kind": "knowledge",
        },
        headers=tenant.headers,
    )
    assert pii.json()["code"] == "personal_data"
    private = await env.client.post(
        "/api/v1/agents/memory",
        json={
            "workspace_id": str(tenant.workspace_id),
            "content": "I like tables.",
            "kind": "preference",
            "scope": "user",
        },
        headers=tenant.headers,
    )
    colleague = make_tenant(env, like=tenant)
    assert {m["content"] for m in await _memories(env, colleague)} == {
        "Prefer concise answers."
    }  # not the private one
    exported = await env.client.get(
        "/api/v1/agents/memory/export",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert len(exported.json()["memories"]) == 2
    assert "attachment" in exported.headers["content-disposition"]
    assert (
        await env.client.get(
            f"/api/v1/agents/memory?workspace_id={tenant.workspace_id}&q=concise",
            headers=tenant.headers,
        )
    ).json()["count"] == 1

    async with env.state.rt.sessions() as session, session.begin():
        await session.execute(
            update(MemoryRecord)
            .where(MemoryRecord.id == uuid.UUID(private.json()["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )
    assert len(await _memories(env, tenant)) == 1
    await sweep(env.state)
    assert (
        len(await _memories(env, tenant, include_expired="true")) == 1
    )  # expired memories are purged

    reader = make_tenant(env, frozenset({"memory:read"}), like=tenant)
    assert (
        await env.client.delete(
            f"/api/v1/agents/memory/{created.json()['id']}", headers=reader.headers
        )
    ).status_code == 403
    outsider = make_tenant(env)
    assert (
        await env.client.delete(
            f"/api/v1/agents/memory/{created.json()['id']}", headers=outsider.headers
        )
    ).status_code == 404
    assert (
        await env.client.delete(
            f"/api/v1/agents/memory/{created.json()['id']}", headers=tenant.headers
        )
    ).status_code == 204


def test_personal_data_detection() -> None:
    assert find_pii("Contact ada@example.com") == ["an email address"]
    assert find_pii("Call +1 (415) 555-0100 today") == ["a phone number"]
    assert find_pii("Call +49 170 1234567") == ["a phone number"]
    assert find_pii("Call 0170-1234567") == ["a phone number"]
    assert "an IBAN" in find_pii("Pay to DE89370400440532013000")
    assert "a card number" in find_pii("Card 4111111111111111 on file")
    assert "a card number" in find_pii("Card 4111 1111 1111 1111 on file")
    # Long identifiers and figures are not personal data.
    assert find_pii("Refunds take 14 days and limits are 5,000 EUR.") == []
    assert find_pii("Order 1796563050833 shipped (ticket 2026-12-06).") == []
    assert find_pii("Card-like but invalid 4111111111111112") == []
