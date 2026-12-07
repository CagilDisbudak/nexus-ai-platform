"""Kafka approval events (exactly-once effect, dead letters) and the dead-letter API (authorization, replay, audit)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import nexus_workflows.main as main_module
import pytest
from nexus_workflows import events
from nexus_workflows.config import Settings
from nexus_workflows.main import create_app
from nexus_workflows.models import DeadLetter, OutboxEvent, ProcessedEvent
from nexus_workflows.runtime import Runtime
from sqlalchemy import select

from nexus_testing.service_auth import FakeAuthorizer, add_principal
from tests.conftest import Env, World, graph, make_engine, make_settings, truncate

pytestmark = pytest.mark.anyio
TOPIC = events.APPROVALS_TOPIC


def envelope(
    env: Env, approval_id: str, status: str = "approved", **overrides: Any
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "approval.decided",
        "schema_version": 1,
        "occurred_at": "2026-12-07T10:00:00Z",
        "organization_id": str(env.world.organization_id),
        "workspace_id": str(env.world.workspace_id),
        "correlation_id": "c",
        "causation_id": None,
        "subject": {"type": "approval", "id": approval_id},
        "producer": "control-plane",
        "payload": {
            "approval_id": approval_id,
            "workspace_id": str(env.world.workspace_id),
            "status": status,
            "comment": "ok",
        },
        **overrides,
    }


async def waiting_approval(env: Env) -> tuple[str, str]:
    """A Human Approval node whose process waits for the decision; returns (approval ID, process instance)."""
    w = env.world
    run_id = w.run(graph({"id": "gate", "type": "human_approval", "config": {"title": "t"}}))
    job_id = w.job(run_id, "gate", "nexus.human_approval")
    await env.engine.poll_once()
    instance = f"pi-{run_id.hex[:8]}"
    w.waiting[(instance, "approval_gate")] = "ex-gate"
    return str(w.completed[job_id]["gate_approval_id"]), instance


async def letters(env: Env) -> list[DeadLetter]:
    async with env.engine.sessions() as session:
        return list((await session.scalars(select(DeadLetter))).all())


async def handle(env: Env, raw: bytes | str, **kwargs: Any) -> str:
    return await events.handle(
        env.engine, env.engine.sessions, raw, topic=TOPIC, backoff_seconds=0, **kwargs
    )


async def test_parse_accepts_only_supported_envelopes() -> None:
    good = {
        "event_id": "1",
        "event_type": "approval.decided",
        "schema_version": 1,
        "occurred_at": "x",
        "organization_id": "o",
        "producer": "p",
        "payload": {},
    }
    assert events.parse(json.dumps(good))["event_id"] == "1"
    for bad in (
        b"not json",
        b"[]",
        json.dumps({**good, "schema_version": 2}),
        json.dumps({**good, "event_type": "run.started"}),
        json.dumps({k: v for k, v in good.items() if k != "producer"}),
        json.dumps({**good, "payload": []}),
    ):
        with pytest.raises(events.InvalidEventError):
            events.parse(bad)


async def test_an_event_is_applied_once_and_duplicates_are_acknowledged(env: Env) -> None:
    approval_id, _instance = await waiting_approval(env)
    event = envelope(env, approval_id)

    assert await handle(env, json.dumps(event)) == "applied"
    assert await handle(env, json.dumps(event)) == "duplicate"

    assert len(env.world.correlated) == 1
    async with env.engine.sessions() as session:
        assert await session.get(ProcessedEvent, event["event_id"]) is not None


async def test_decisions_of_other_approvals_are_acknowledged_without_effect(env: Env) -> None:
    """Approval events cover every approval (agents, hub tools); only workflow approvals are correlated."""
    assert await handle(env, json.dumps(envelope(env, str(uuid.uuid4())))) == "applied"

    assert env.world.correlated == []
    assert await letters(env) == []


async def test_a_decision_the_process_is_not_waiting_for_is_retried_then_dead_lettered(
    env: Env,
) -> None:
    approval_id, _instance = await waiting_approval(env)
    env.world.waiting.clear()

    assert (
        await handle(env, json.dumps(envelope(env, approval_id)), max_attempts=2) == "dead_lettered"
    )

    [letter] = await letters(env)
    assert "NotWaitingError" in letter.reason
    assert len(letter.history) == 2


async def test_malformed_events_are_dead_lettered_without_a_workspace(env: Env) -> None:
    assert await handle(env, b"{broken", key="k") == "dead_lettered"

    [letter] = await letters(env)
    assert letter.reason == "The event is not JSON."
    assert letter.payload == {"raw": "{broken"}
    assert (letter.workspace_id, letter.organization_id, letter.key) == (None, None, "k")


async def test_an_event_that_keeps_failing_is_dead_lettered_with_its_history(env: Env) -> None:
    approval_id, _instance = await waiting_approval(env)
    env.world.waiting.clear()

    def broken(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("bridge down")

    original = env.world.handle
    env.world.handle = lambda request: (  # type: ignore[method-assign]
        broken(request) if "process-api" in str(request.url) else original(request)
    )
    try:
        assert (
            await handle(env, json.dumps(envelope(env, approval_id)), max_attempts=3)
            == "dead_lettered"
        )
    finally:
        env.world.handle = original  # type: ignore[method-assign]

    [letter] = await letters(env)
    assert [attempt["attempt"] for attempt in letter.history] == [1, 2, 3]
    assert "unreachable" in letter.reason
    assert letter.workspace_id == env.world.workspace_id
    assert letter.organization_id == env.world.organization_id
    assert letter.status == "open"


# --- dead-letter API ------------------------------------------------------------------------------------------


class Api:
    def __init__(self, client: httpx.AsyncClient, authorizer: FakeAuthorizer, rt: Runtime) -> None:
        self.client = client
        self.authorizer = authorizer
        self.rt = rt

    def token(
        self, env: Env, permissions: frozenset[str], *, workspace: uuid.UUID | None = None
    ) -> dict[str, str]:
        workspace_id = workspace or env.world.workspace_id
        token, _user = add_principal(
            self.authorizer,
            organization_id=env.world.organization_id,
            workspaces={workspace_id: "internal"},
            permissions=permissions,
        )
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def api(env: Env) -> AsyncIterator[Api]:
    app = create_app(make_settings())
    lifespan = app.router.lifespan_context(app)
    await lifespan.__aenter__()
    rt: Runtime = app.state.workflows
    authorizer = FakeAuthorizer()
    rt.authorizer = authorizer  # type: ignore[assignment]
    rt.engine = env.engine
    rt.sessions = env.engine.sessions
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://workflows.test"
    )
    try:
        yield Api(client, authorizer, rt)
    finally:
        await client.aclose()
        await lifespan.__aexit__(None, None, None)


async def dead_letter(env: Env) -> tuple[DeadLetter, str]:
    approval_id, instance = await waiting_approval(env)
    env.world.waiting.clear()
    env.world.active_instances.add(instance)
    # The process has not reached its message event: correlation keeps failing, so the event is dead-lettered.
    original = env.world.handle

    def failing(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "runtime/executions" in str(request.url):
            return httpx.Response(500, json={"message": "boom"})
        return original(request)

    env.world.handle = failing  # type: ignore[method-assign]
    try:
        assert (
            await handle(env, json.dumps(envelope(env, approval_id)), max_attempts=1)
            == "dead_lettered"
        )
    finally:
        env.world.handle = original  # type: ignore[method-assign]
    [letter] = await letters(env)
    env.world.waiting[(instance, "approval_gate")] = "ex-gate"
    return letter, approval_id


async def audit(env: Env) -> list[dict[str, Any]]:
    async with env.engine.sessions() as session:
        return [dict(row.payload) for row in (await session.scalars(select(OutboxEvent))).all()]


async def test_listing_requires_workflow_manage_in_the_workspace(env: Env, api: Api) -> None:
    letter, _ = await dead_letter(env)
    path = f"/api/v1/workflow-dead-letters?workspace_id={env.world.workspace_id}"

    assert (await api.client.get(path)).status_code == 401
    reader = api.token(env, frozenset({"workflow:read"}))
    denied = await api.client.get(path, headers=reader)
    assert (denied.status_code, denied.json()["code"]) == (403, "permission_denied")
    manager = api.token(env, frozenset({"workflow:manage"}))
    listed = await api.client.get(path, headers=manager)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [str(letter.id)]
    assert listed.json()[0]["history"][0]["attempt"] == 1
    assert (await api.client.get(path + "&status=replayed", headers=manager)).json() == []


async def test_other_workspaces_cannot_see_or_replay_a_dead_letter(env: Env, api: Api) -> None:
    letter, _ = await dead_letter(env)
    other_workspace = uuid.uuid4()
    outsider = api.token(env, frozenset({"workflow:manage"}), workspace=other_workspace)

    listed = await api.client.get(
        f"/api/v1/workflow-dead-letters?workspace_id={other_workspace}", headers=outsider
    )
    replay = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/replay", headers=outsider
    )
    discard = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/discard", headers=outsider
    )

    assert listed.json() == []
    assert replay.status_code == 404
    assert discard.status_code == 404
    assert env.world.correlated == []


async def test_replay_applies_the_event_once_and_is_audited(env: Env, api: Api) -> None:
    letter, approval_id = await dead_letter(env)
    manager = api.token(env, frozenset({"workflow:manage"}))

    replayed = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/replay", headers=manager
    )
    again = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/replay", headers=manager
    )

    assert replayed.status_code == 200, replayed.text
    assert replayed.json()["outcome"] == "replayed"
    assert replayed.json()["dead_letter"]["status"] == "replayed"
    assert replayed.json()["dead_letter"]["resolved_by"]
    assert (again.status_code, again.json()["code"]) == (409, "dead_letter_closed")
    assert [c["variables"]["gate_decision"] for c in env.world.correlated] == ["approved"]
    [event] = await audit(env)
    assert event["action"] == "workflow.dead_letter.replayed"
    assert event["resource_id"] == str(letter.id)
    assert event["workspace_id"] == str(env.world.workspace_id)
    # The same event arriving from Kafka later is a duplicate.
    assert await handle(env, json.dumps(letter.payload)) == "duplicate"
    assert approval_id


async def test_a_replay_of_an_already_processed_event_discards_the_letter(
    env: Env, api: Api
) -> None:
    letter, _ = await dead_letter(env)
    async with env.engine.sessions() as session, session.begin():
        session.add(ProcessedEvent(event_id=letter.payload["event_id"], topic=TOPIC))
    manager = api.token(env, frozenset({"workflow:manage"}))

    response = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/replay", headers=manager
    )

    assert response.json()["outcome"] == "already_processed"
    assert response.json()["dead_letter"]["status"] == "discarded"
    assert env.world.correlated == []


async def test_a_failed_replay_keeps_the_letter_open_and_records_the_attempt(
    env: Env, api: Api
) -> None:
    letter, _ = await dead_letter(env)
    env.world.waiting.clear()
    original = env.world.handle
    env.world.handle = lambda request: (  # type: ignore[method-assign]
        httpx.Response(500, json={"message": "boom"})
        if "runtime/executions" in str(request.url)
        else original(request)
    )
    manager = api.token(env, frozenset({"workflow:manage"}))

    response = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/replay", headers=manager
    )

    assert response.json()["outcome"] == "failed"
    assert response.json()["dead_letter"]["status"] == "open"
    assert response.json()["dead_letter"]["history"][-1]["attempt"] == "replay"
    [event] = await audit(env)
    assert event["outcome"] == "failure"


async def test_discard_closes_the_letter_once(env: Env, api: Api) -> None:
    letter, _ = await dead_letter(env)
    manager = api.token(env, frozenset({"workflow:manage"}))

    first = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/discard", headers=manager
    )
    second = await api.client.post(
        f"/api/v1/workflow-dead-letters/{letter.id}/discard", headers=manager
    )

    assert first.json()["status"] == "discarded"
    assert second.status_code == 409
    assert env.world.correlated == []
    assert [e["action"] for e in await audit(env)] == ["workflow.dead_letter.discarded"]


async def test_health_endpoints(env: Env, api: Api) -> None:
    live = await api.client.get("/health/live")
    ready = await api.client.get("/health/ready")

    assert live.json()["status"] == "ok"
    # No bridge is reachable in tests: readiness reports it honestly.
    assert ready.status_code == 503
    assert ready.json()["checks"]["database"] == "ok"
    assert ready.json()["checks"]["workflow_bridge"].startswith("error")


@pytest.mark.usefixtures("_migrated")
async def test_worker_loops_process_jobs_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's background loops acquire jobs and sweep approvals on their own."""
    settings = make_settings(worker_enabled=True, poll_seconds=0.05, approval_sweep_seconds=0.05)
    world = World()
    engine, http, database = await make_engine(settings, world)
    original = main_module.runtime

    @asynccontextmanager
    async def with_fakes(s: Settings) -> AsyncIterator[Runtime]:
        async with original(s) as rt:
            rt.engine = engine
            yield rt

    monkeypatch.setattr(main_module, "runtime", with_fakes)
    app = create_app(settings)
    lifespan = app.router.lifespan_context(app)
    run_id = world.run(graph({"id": "c", "type": "condition", "config": {"expression": "1 < 2"}}))
    job_id = world.job(run_id, "c", "nexus.condition")
    try:
        await lifespan.__aenter__()
        try:
            for _ in range(200):
                if job_id in world.completed:
                    break
                await asyncio.sleep(0.02)
        finally:
            await lifespan.__aexit__(None, None, None)
        assert world.completed[job_id] == {"c_result": True}
    finally:
        await truncate(engine)
        await http.aclose()
        await database.dispose()
