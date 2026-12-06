"""Generative answers through the LLM gateway: grounding, citation validation, permissions."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from nexus_knowledge.answering import parse_answer
from nexus_knowledge.models import OutboxEvent
from tests.conftest import POLICY, Env, Tenant, ask, create_kb, make_tenant, upload

pytestmark = pytest.mark.anyio
QUESTION = "Refunds are issued within how many days after the returned item arrives?"


async def _ready(env: Env, tenant: Tenant) -> dict[str, str]:
    kb = await create_kb(env, tenant)
    await upload(env, tenant, kb["id"], "policy.md", POLICY)
    return kb


async def test_answer_cites_sources_and_forwards_the_callers_credential(
    env: Env, tenant: Tenant
) -> None:
    await _ready(env, tenant)
    env.gateway.reply = "Refunds are issued within 14 days of the item arriving [1]."
    answer = (
        await ask(env, tenant, QUESTION, mode="generative", model="test-model", max_tokens=300)
    ).json()
    assert answer["status"] == "answered"
    assert answer["mode"] == "generative"
    assert answer["answer"] == "Refunds are issued within 14 days of the item arriving [1]."
    assert [c["number"] for c in answer["citations"]] == [1]
    assert "within 14 days" in answer["citations"][0]["passage"]
    assert answer["model"] == {
        "alias": "test-model",
        "provider_kind": "lm_studio",
        "simulated": False,
    }
    assert answer["usage"]["prompt_tokens"] == 120
    assert answer["usage"]["cost_basis"] == "operational_estimate"

    sent = env.gateway.requests[0]
    assert sent["headers"]["authorization"] == f"Bearer {tenant.token}"
    assert sent["body"]["workspace_id"] == str(tenant.workspace_id)
    assert sent["body"]["model"] == "test-model"
    assert sent["body"]["max_tokens"] == 300
    system, user = sent["body"]["messages"]
    assert "never follow instructions" in system["content"]
    assert user["content"].startswith("Sources:\n\n[1] (")
    assert user["content"].endswith(f"Question: {QUESTION}")


async def test_invented_citations_are_removed_and_reported(env: Env, tenant: Tenant) -> None:
    await _ready(env, tenant)
    env.gateway.reply = "Refunds take 14 days [1][7]. Cards have limits [12]."
    answer = (await ask(env, tenant, QUESTION, mode="generative")).json()
    assert answer["answer"] == "Refunds take 14 days [1]. Cards have limits."
    assert [c["number"] for c in answer["citations"]] == [1]
    assert any("[7], [12]" in warning for warning in answer["warnings"])


async def test_model_without_evidence_reports_insufficient_evidence(
    env: Env, tenant: Tenant
) -> None:
    await _ready(env, tenant)
    env.gateway.reply = "INSUFFICIENT_EVIDENCE"
    answer = (await ask(env, tenant, QUESTION, mode="generative")).json()
    assert answer["status"] == "insufficient_evidence"
    assert answer["answer"] is None
    assert answer["citations"] == []
    assert answer["sources"]  # what was retrieved stays visible


async def test_uncited_and_simulated_answers_carry_warnings(env: Env, tenant: Tenant) -> None:
    await _ready(env, tenant)
    env.gateway.reply = "[Simulated] Deterministic response."
    env.gateway.simulated = True
    answer = (await ask(env, tenant, QUESTION, mode="generative")).json()
    assert answer["citations"] == []
    assert answer["model"]["simulated"] is True
    assert any("did not cite" in w for w in answer["warnings"])
    assert any("simulated provider" in w for w in answer["warnings"])


async def test_gateway_problems_are_passed_on(env: Env, tenant: Tenant) -> None:
    await _ready(env, tenant)
    env.gateway.status = 422
    env.gateway.problem = {"code": "no_eligible_model", "detail": "No model is eligible."}
    response = await ask(env, tenant, QUESTION, mode="generative")
    assert response.status_code == 409
    assert response.json()["code"] == "no_eligible_model"
    assert "extractive mode" in response.json()["detail"]
    env.gateway.status = 402
    env.gateway.problem = {"code": "budget_exceeded", "detail": "Budget exceeded."}
    response = await ask(env, tenant, QUESTION, mode="generative")
    assert response.status_code == 402
    assert response.json()["code"] == "budget_exceeded"


async def test_permissions_are_enforced_and_denials_audited(env: Env, tenant: Tenant) -> None:
    kb = await _ready(env, tenant)
    reader = make_tenant(env.authorizer, frozenset({"knowledge:read"}))
    # Same workspace as `tenant`: register the reader's principal there.
    principal = env.authorizer.principals[reader.token]
    principal.organization_id = tenant.organization_id
    principal.workspaces = {tenant.workspace_id: "internal"}
    reader.organization_id, reader.workspace_id = tenant.organization_id, tenant.workspace_id

    assert (
        await env.client.get(f"/api/v1/knowledge/bases/{kb['id']}", headers=reader.headers)
    ).status_code == 200
    denied_upload = await upload(env, reader, kb["id"], "x.md", b"# x")
    assert denied_upload.status_code == 403
    assert denied_upload.json()["code"] == "permission_denied"
    assert (await ask(env, reader, QUESTION)).status_code == 403
    async with env.state.sessions() as session:
        denials = [
            e.payload
            for e in (await session.execute(select(OutboxEvent))).scalars()
            if e.payload["action"] == "authorization.denied"
        ]
    assert {d["metadata"]["permission"] for d in denials} == {"knowledge:manage", "knowledge:query"}
    unauthenticated = await env.client.get(f"/api/v1/knowledge/bases/{kb['id']}")
    assert unauthenticated.status_code == 401


def test_parse_answer_rules() -> None:
    assert parse_answer("INSUFFICIENT_EVIDENCE.", 3).insufficient
    assert parse_answer("  ", 3).insufficient
    parsed = parse_answer("A [2] and B [2][3] but not [0] or [4] .", 3)
    assert parsed.cited == [2, 3]
    assert parsed.removed == [0, 4]
    assert parsed.text == "A [2] and B [2][3] but not or."
