"""Executions end to end: multi-agent runs, idempotency, crash recovery, limits, lifecycle, permissions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from nexus_agents import lifecycle
from nexus_agents.api.executions import Cursor, committed_events, parse_cursor
from nexus_agents.clients import UpstreamError
from nexus_agents.models import Artifact, Execution, ExecutionEvent, OutboxEvent, ToolInvocation
from tests.conftest import (
    Env,
    Tenant,
    call,
    create_agent,
    detail,
    events,
    install_defaults,
    make_tenant,
    reply,
    submit,
    supervisor_research_responder,
)

pytestmark = pytest.mark.anyio


async def test_supervisor_delegates_to_research_and_streams_a_timeline(
    env: Env, tenant: Tenant
) -> None:
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder()
    response = await submit(
        env, tenant, "supervisor", "How long do refunds take? Write a short report."
    )
    assert response.status_code == 201, response.text
    execution = response.json()
    assert execution["status"] == "QUEUED"
    assert env.queue.queued == [uuid.UUID(execution["id"])]
    # The delegation covers what the agent tree may use, and nothing the caller lacks.
    assert set(env.control_plane.issued[0]["scopes"]) == {
        "model:invoke",
        "agent:execute",
        "knowledge:query",
        "memory:read",
    }

    assert await env.run(execution["id"]) == "COMPLETED"
    result = await detail(env, tenant, execution["id"])
    assert result["status"] == "COMPLETED"
    assert result["output"] == "Refunds take 14 days (Refund policy, v2). The report is saved."
    assert [c["agent_key"] for c in result["children"]] == ["research"]
    assert result["children"][0]["status"] == "COMPLETED"
    assert result["children"][0]["output"].startswith("Refunds take 14 days")
    assert {t["tool"] for t in result["tool_invocations"]} == {"delegate_to_agent", "create_report"}
    assert result["artifacts"][0]["title"] == "Refunds"
    assert (
        result["tokens_used"] == 3 * 50 + 2 * 50
    )  # supervisor + research turns, counted on the root
    # The gateway and knowledge calls used the delegation, never the user's token.
    assert {c["token"] for c in env.gateway.calls} == {env.control_plane.issued[0]["token"]}
    assert env.knowledge.calls[0]["token"] == env.control_plane.issued[0]["token"]

    timeline = await events(env, tenant, execution["id"])
    types = [e["type"] for e in timeline]
    assert types[0] == "created"
    assert {"delegated", "tool_call", "tool_result", "model_response", "final_answer"} <= set(types)
    statuses = [
        (e["payload"]["from"], e["payload"]["to"])
        for e in timeline
        if e["type"] == "status" and e["execution_id"] == execution["id"]
    ]
    assert statuses[0] == ("CREATED", "QUEUED")
    assert ("QUEUED", "RUNNING") in statuses
    assert ("RUNNING", "WAITING_FOR_TOOL") in statuses
    assert statuses[-1] == ("RUNNING", "COMPLETED")
    # Sub-agent events appear in the same timeline.
    assert any(e["execution_id"] == result["children"][0]["id"] for e in timeline)
    async with env.state.rt.sessions() as session:
        actions = {
            e.payload["action"] for e in (await session.execute(select(OutboxEvent))).scalars()
        }
    assert {"execution.submitted", "execution.completed", "agent.tool_invoked"} <= actions


async def test_parallel_delegations_run_concurrently(env: Env, tenant: Tenant) -> None:
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder(report=False, parallel=True)
    execution = (await submit(env, tenant, "supervisor", "Two questions")).json()
    assert await env.run(execution["id"]) == "COMPLETED"
    result = await detail(env, tenant, execution["id"])
    assert len(result["children"]) == 2
    assert all(child["status"] == "COMPLETED" for child in result["children"])


async def test_idempotent_submission(env: Env, tenant: Tenant) -> None:
    await install_defaults(env, tenant)
    first = await submit(env, tenant, "research", "Refunds?", key="order-42")
    again = await submit(env, tenant, "research", "Refunds?", key="order-42")
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.headers["Idempotent-Replay"] == "true"
    assert again.json()["id"] == first.json()["id"]
    conflict = await submit(env, tenant, "research", "Something else", key="order-42")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "idempotency_conflict"
    other = make_tenant(env, like=tenant)  # another person may use the same key
    assert (await submit(env, other, "research", "Refunds?", key="order-42")).status_code == 201
    assert len(env.queue.queued) == 2
    no_key = [await submit(env, tenant, "research", "Refunds?") for _ in range(2)]
    assert no_key[0].json()["id"] != no_key[1].json()["id"]


async def test_killed_worker_resumes_from_checkpoint_without_repeating_side_effects(
    env: Env, tenant: Tenant
) -> None:
    """Phase 4 acceptance criterion 2."""
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder()
    execution = (await submit(env, tenant, "supervisor", "Refunds report")).json()
    # Calls: 1 supervisor delegates, 2-3 research, 4 supervisor saves the report, 5 supervisor answers.
    env.gateway.kill_on_call = 5
    from tests.conftest import WorkerKilled

    with pytest.raises(WorkerKilled):
        await env.run(execution["id"])
    async with env.state.rt.sessions() as session:
        row = await session.get(Execution, uuid.UUID(execution["id"]))
        assert row is not None
        assert row.status == "RUNNING"  # nothing recorded the crash
        reports = (await session.execute(select(func.count()).select_from(Artifact))).scalar_one()
        assert reports == 1
    # A fresh worker sees the run is not abandoned yet, then takes it over once the heartbeat is stale.
    assert await env.run(execution["id"]) is None
    async with env.state.rt.sessions() as session, session.begin():
        await session.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(execution["id"]))
            .values(heartbeat_at=datetime.now(UTC) - timedelta(minutes=5))
        )
    assert await env.run(execution["id"]) == "COMPLETED"
    async with env.state.rt.sessions() as session:
        reports = (await session.execute(select(func.count()).select_from(Artifact))).scalar_one()
        delegations = (
            await session.execute(
                select(func.count())
                .select_from(ToolInvocation)
                .where(ToolInvocation.tool == "delegate_to_agent")
            )
        ).scalar_one()
    assert reports == 1  # the side effect was not repeated
    assert delegations == 1
    research_calls = [
        c for c in env.gateway.calls if "Research agent" in c["body"]["messages"][0]["content"]
    ]
    assert len(research_calls) == 2  # the completed sub-agent was not run again
    result = await detail(env, tenant, execution["id"])
    assert result["attempts"] == 2
    assert "resumed" in [e["type"] for e in await events(env, tenant, execution["id"])]


async def test_iteration_limit_deadline_budget_and_cancellation(env: Env, tenant: Tenant) -> None:
    await create_agent(env, tenant, "looper", tools=["recall_memory"], max_iterations=3)
    env.gateway.responder = lambda _body: reply("again", [call("recall_memory", {"query": "x"})])
    looping = (await submit(env, tenant, "looper", "loop")).json()
    assert await env.run(looping["id"]) == "FAILED"
    failed = await detail(env, tenant, looping["id"])
    assert failed["error_code"] == "iteration_limit"
    assert failed["iterations"] == 3

    await create_agent(env, tenant, "spender", tools=["recall_memory"], token_budget=1000)
    env.gateway.responder = lambda _body: reply(
        "more", [call("recall_memory", {"query": "x"})], tokens=600
    )
    spender = (await submit(env, tenant, "spender", "spend")).json()
    assert await env.run(spender["id"]) == "FAILED"
    assert (await detail(env, tenant, spender["id"]))["error_code"] == "budget_exceeded"

    await create_agent(env, tenant, "slow")
    late = (await submit(env, tenant, "slow", "late")).json()
    async with env.state.rt.sessions() as session, session.begin():
        await session.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(late["id"]))
            .values(deadline_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert await env.run(late["id"]) == "TIMED_OUT"
    assert (await detail(env, tenant, late["id"]))["error_code"] == "deadline_exceeded"

    queued = (await submit(env, tenant, "slow", "never runs")).json()
    cancelled = await env.client.post(
        f"/api/v1/agents/executions/{queued['id']}/cancel", headers=tenant.headers
    )
    assert cancelled.json()["status"] == "CANCELLED"
    assert await env.run(queued["id"]) is None
    again = await env.client.post(
        f"/api/v1/agents/executions/{queued['id']}/cancel", headers=tenant.headers
    )
    assert again.status_code == 409


async def test_cancellation_while_running_stops_the_tree(env: Env, tenant: Tenant) -> None:
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder(report=False)
    execution = (await submit(env, tenant, "supervisor", "Refunds")).json()

    async def cancel_after_first_call(count: int) -> None:
        if count == 1:  # the supervisor has just decided to delegate
            response = await env.client.post(
                f"/api/v1/agents/executions/{execution['id']}/cancel", headers=tenant.headers
            )
            assert response.status_code == 200

    env.gateway.after_call = cancel_after_first_call
    assert await env.run(execution["id"]) == "CANCELLED"
    result = await detail(env, tenant, execution["id"])
    assert result["status"] == "CANCELLED"
    assert result["error_code"] == "cancelled"
    assert len(env.gateway.calls) == 1  # no further model calls after the cancellation
    assert all(child["status"] in {"CANCELLED"} for child in result["children"])


async def test_pause_resume_and_retry(env: Env, tenant: Tenant) -> None:
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder(report=False)
    execution = (await submit(env, tenant, "research", "Refunds?")).json()
    paused = await env.client.post(
        f"/api/v1/agents/executions/{execution['id']}/pause", headers=tenant.headers
    )
    assert paused.status_code == 200
    assert await env.run(execution["id"]) == "PAUSED"
    resumed = await env.client.post(
        f"/api/v1/agents/executions/{execution['id']}/resume", headers=tenant.headers
    )
    assert resumed.json()["status"] == "QUEUED"
    assert len(env.control_plane.issued) == 2  # resuming refreshes the delegation
    assert await env.run(execution["id"]) == "COMPLETED"

    env.gateway.fail_with = UpstreamError(503, "providers_unavailable", "All providers are down.")
    failing = (await submit(env, tenant, "research", "Refunds again?")).json()
    assert await env.run(failing["id"]) == "FAILED"
    assert (await detail(env, tenant, failing["id"]))["error_code"] == "providers_unavailable"
    other = make_tenant(env, like=tenant)
    refused = await env.client.post(
        f"/api/v1/agents/executions/{failing['id']}/retry", headers=other.headers
    )
    assert refused.status_code == 403
    env.gateway.fail_with = None
    retried = await env.client.post(
        f"/api/v1/agents/executions/{failing['id']}/retry", headers=tenant.headers
    )
    assert retried.json()["status"] == "QUEUED"
    assert await env.run(failing["id"]) == "COMPLETED"
    invalid = await env.client.post(
        f"/api/v1/agents/executions/{failing['id']}/resume", headers=tenant.headers
    )
    assert invalid.status_code == 409


async def test_tools_require_the_requesters_permissions(env: Env, tenant: Tenant) -> None:
    limited = make_tenant(
        env,
        frozenset({"agent:read", "agent:configure", "agent:execute", "model:invoke"}),
        like=tenant,
    )
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder(report=False)
    execution = (await submit(env, limited, "research", "Refunds?")).json()
    assert "knowledge:query" not in env.control_plane.issued[-1]["scopes"]
    assert await env.run(execution["id"]) == "COMPLETED"
    result = await detail(env, limited, execution["id"])
    search = next(t for t in result["tool_invocations"] if t["tool"] == "knowledge_search")
    assert search["status"] == "denied"
    assert "knowledge:query" in search["error"]
    assert env.knowledge.calls == []
    no_model = make_tenant(env, frozenset({"agent:read", "agent:execute"}), like=tenant)
    assert (await submit(env, no_model, "research", "x")).status_code == 403


async def test_output_schema_is_enforced(env: Env, tenant: Tenant) -> None:
    schema = {"type": "object", "properties": {"days": {"type": "integer"}}, "required": ["days"]}
    await create_agent(env, tenant, "structured", output_schema=schema)
    answers = iter(['{"days": "fourteen"}', '{"days": 14}'])
    env.gateway.responder = lambda _body: reply(next(answers))
    ok = (await submit(env, tenant, "structured", "Days?")).json()
    assert await env.run(ok["id"]) == "COMPLETED"
    assert (await detail(env, tenant, ok["id"]))["output"] == '{"days": 14}'
    env.gateway.responder = lambda _body: reply("not json")
    bad = (await submit(env, tenant, "structured", "Days?")).json()
    assert await env.run(bad["id"]) == "FAILED"
    assert (await detail(env, tenant, bad["id"]))["error_code"] == "output_schema_violation"


async def test_sse_stream_and_tenant_isolation(env: Env, tenant: Tenant) -> None:
    await install_defaults(env, tenant)
    env.gateway.responder = supervisor_research_responder(report=False)
    execution = (await submit(env, tenant, "research", "Refunds?")).json()
    await env.run(execution["id"])
    async with env.client.stream(
        "GET", f"/api/v1/agents/executions/{execution['id']}/stream", headers=tenant.headers
    ) as stream:
        body = "".join([chunk async for chunk in stream.aiter_text()])
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "event: created" in body
    assert "event: final_answer" in body
    assert body.rstrip().endswith('data: {"status": "COMPLETED"}')
    ids = [line[4:] for line in body.splitlines() if line.startswith("id: ")]
    assert len(ids) == len(set(ids)) > 3
    async with env.client.stream(
        "GET",
        f"/api/v1/agents/executions/{execution['id']}/stream",
        headers={**tenant.headers, "Last-Event-ID": ids[0]},
    ) as resumed:
        resumed_body = "".join([chunk async for chunk in resumed.aiter_text()])
    assert [line[4:] for line in resumed_body.splitlines() if line.startswith("id: ")] == ids[1:]

    outsider = make_tenant(env)
    for method, path in [
        ("GET", f"/api/v1/agents/executions/{execution['id']}"),
        ("GET", f"/api/v1/agents/executions/{execution['id']}/events"),
        ("GET", f"/api/v1/agents/executions/{execution['id']}/stream"),
        ("POST", f"/api/v1/agents/executions/{execution['id']}/cancel"),
    ]:
        assert (await env.client.request(method, path, headers=outsider.headers)).status_code == 404
    assert (
        await submit(env, outsider, "research", "steal")
    ).status_code == 404  # no such agent in its workspace
    listing = await env.client.get(
        "/api/v1/agents/executions",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=outsider.headers,
    )
    assert listing.status_code == 404


def test_lifecycle_transitions() -> None:
    lifecycle.check("CREATED", "QUEUED")
    lifecycle.check("RUNNING", "WAITING_FOR_TOOL")
    lifecycle.check("FAILED", "QUEUED")
    for current, target in [
        ("COMPLETED", "RUNNING"),
        ("CANCELLED", "QUEUED"),
        ("QUEUED", "COMPLETED"),
        ("PAUSED", "RUNNING"),
    ]:
        with pytest.raises(lifecycle.InvalidTransitionError):
            lifecycle.check(current, target)
    assert lifecycle.is_terminal("TIMED_OUT")
    assert not lifecycle.is_terminal("PAUSED")


async def test_stream_order_never_skips_an_event_committed_late(env: Env, tenant: Tenant) -> None:
    """Parallel sub-agents commit events out of ID order; the live cursor must still deliver every event."""
    await create_agent(env, tenant, "solo")
    execution = (await submit(env, tenant, "solo", "x")).json()
    root = uuid.UUID(execution["id"])
    sessions = env.state.rt.sessions

    async def drain(cursor: Cursor) -> tuple[list[str], Cursor]:
        async with sessions() as s:
            rows = await committed_events(s, root, cursor)
        return [r.type for r in rows], ((rows[-1].tx_id, rows[-1].id) if rows else cursor)

    seen, cursor = await drain((0, 0))
    assert seen == ["created", "status"]

    def event(type_: str) -> ExecutionEvent:
        return ExecutionEvent(
            organization_id=tenant.organization_id,
            workspace_id=tenant.workspace_id,
            root_execution_id=root,
            execution_id=root,
            type=type_,
            payload={},
        )

    async with sessions() as slow:
        await slow.begin()
        slow.add(event("slow"))
        await slow.flush()  # draws the lower ID and keeps its transaction open
        async with sessions() as fast, fast.begin():
            fast.add(event("fast"))
        assert (await drain(cursor))[0] == []  # held back while an older transaction is in progress
        await slow.commit()
    seen, cursor = await drain(cursor)
    assert seen == ["slow", "fast"]
    assert (await drain(cursor))[0] == []
    assert parse_cursor(f"{cursor[0]}-{cursor[1]}") == cursor
    assert parse_cursor("42") == parse_cursor("garbage") == (0, 0)
