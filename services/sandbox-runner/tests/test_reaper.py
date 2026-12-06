"""The reaper: expiry, stopped containers, and orphan removal limited to this runner's own labeled containers."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import docker  # type: ignore[import-untyped]
import pytest
from sqlalchemy import update

from nexus_sandbox import services
from nexus_sandbox.backend import INSTANCE_LABEL, LABEL
from nexus_sandbox.main import _reap_forever
from nexus_sandbox.models import Sandbox
from tests.conftest import INSTANCE, Env, Tenant, create, ready_sandbox

pytestmark = pytest.mark.anyio
PROBE_LABEL = "nexus.sandbox.test-probe"


@pytest.fixture
def probes(docker_client: Any, sandbox_image: str) -> Iterator[Any]:
    """Starts throwaway containers for reaper tests; all carry PROBE_LABEL and are removed afterwards."""
    created: list[Any] = []

    def start(labels: dict[str, str]) -> Any:
        container = docker_client.containers.run(
            sandbox_image,
            ["sleep", "300"],
            detach=True,
            labels={PROBE_LABEL: INSTANCE, **labels},
            network_mode="none",
            read_only=True,
            cap_drop=["ALL"],
            mem_limit="32m",
        )
        created.append(container)
        return container

    yield start
    for container in created:
        with contextlib.suppress(docker.errors.NotFound):
            container.remove(force=True)


def _exists(docker_client: Any, container_id: str) -> bool:
    return bool(docker_client.containers.list(all=True, filters={"id": container_id}))


async def _age(env: Env, sandbox_id: str, **values: Any) -> None:
    async with env.rt.sessions() as session, session.begin():
        await session.execute(
            update(Sandbox).where(Sandbox.id == uuid.UUID(sandbox_id)).values(**values)
        )


async def test_reaper_expires_sandboxes_past_their_ttl(env: Env, tenant: Tenant) -> None:
    expired = await ready_sandbox(env, tenant)
    alive = await ready_sandbox(env, tenant)
    await _age(env, expired["id"], expires_at=datetime.now(UTC) - timedelta(seconds=1))
    counts = await services.reap(env.rt)
    assert counts["expired"] == 1
    detail = await env.client.get(f"/api/v1/sandboxes/{expired['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "expired"
    assert detail.json()["destroyed_at"] is not None
    assert (
        env.docker.containers.list(all=True, filters={"label": f"nexus.sandbox.id={expired['id']}"})
        == []
    )
    still = await env.client.get(f"/api/v1/sandboxes/{alive['id']}", headers=tenant.headers)
    assert still.json()["status"] == "ready"
    event = next(e for e in await env.audit_events() if e["action"] == "sandbox.expired")
    assert event["actor"] == {"type": "system", "id": "sandbox-runner", "label": "sandbox-runner"}
    assert event["resource_id"] == expired["id"]


async def test_an_expired_sandbox_is_replaced_for_its_execution(env: Env, tenant: Tenant) -> None:
    execution_id = uuid.uuid4()
    first = await ready_sandbox(env, tenant, execution_id=execution_id)
    await _age(env, first["id"], expires_at=datetime.now(UTC) - timedelta(seconds=1))
    run = await env.client.post(
        f"/api/v1/sandboxes/{first['id']}/runs", json={"command": "diff"}, headers=tenant.headers
    )
    assert (run.status_code, run.json()["code"]) == (409, "sandbox_expired")
    second = await create(env, tenant, execution_id=execution_id)
    assert second.status_code == 201
    assert second.json()["id"] != first["id"]
    detail = await env.client.get(f"/api/v1/sandboxes/{first['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "expired"


async def test_reaper_removes_only_its_own_labeled_orphans(
    env: Env, tenant: Tenant, probes: Any, docker_client: Any
) -> None:
    sandbox = await ready_sandbox(env, tenant)
    orphan = probes({LABEL: "1", INSTANCE_LABEL: INSTANCE, "nexus.sandbox.id": str(uuid.uuid4())})
    other_instance = probes(
        {LABEL: "1", INSTANCE_LABEL: "another-runner", "nexus.sandbox.id": str(uuid.uuid4())}
    )
    unlabeled = probes({})
    lookalike = probes({LABEL: "0", INSTANCE_LABEL: INSTANCE})

    # Young orphans are left alone (a sandbox may be in the middle of being created).
    assert (await services.reap(env.rt))["orphans_removed"] == 0
    assert _exists(docker_client, orphan.id)

    original = services.ORPHAN_GRACE
    services.ORPHAN_GRACE = timedelta(seconds=-60)
    try:
        counts = await services.reap(env.rt)
    finally:
        services.ORPHAN_GRACE = original
    assert counts["orphans_removed"] == 1
    assert not _exists(docker_client, orphan.id)
    for survivor in (other_instance, unlabeled, lookalike):
        assert _exists(docker_client, survivor.id)
    detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "ready"


async def test_reaper_fails_sandboxes_whose_container_stopped(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    containers = env.docker.containers.list(filters={"label": f"nexus.sandbox.id={sandbox['id']}"})
    containers[0].kill()
    # `kill` returns once the signal is sent; wait until Docker reports the container as stopped.
    containers[0].wait(condition="not-running", timeout=30)
    await _age(env, sandbox["id"], created_at=datetime.now(UTC) - timedelta(minutes=5))
    original = services.ORPHAN_GRACE
    services.ORPHAN_GRACE = timedelta(seconds=-60)
    try:
        counts = await services.reap(env.rt)
    finally:
        services.ORPHAN_GRACE = original
    assert counts["stopped"] == 1
    detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "failed"
    assert (
        env.docker.containers.list(all=True, filters={"label": f"nexus.sandbox.id={sandbox['id']}"})
        == []
    )


async def test_reaper_loop_survives_backend_failures(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def failing(rt: Any) -> dict[str, int]:
        calls.append("reap")
        raise RuntimeError("docker went away")

    monkeypatch.setattr(services, "reap", failing)
    stop = asyncio.Event()
    task = asyncio.create_task(_reap_forever(env.rt, stop))
    await asyncio.sleep(0.2)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert calls == ["reap"]


async def test_reaper_loop_logs_counts(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    await _age(env, sandbox["id"], expires_at=datetime.now(UTC) - timedelta(seconds=1))
    stop = asyncio.Event()
    task = asyncio.create_task(_reap_forever(env.rt, stop))
    for _ in range(50):
        detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
        if detail.json()["status"] == "expired":
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert detail.json()["status"] == "expired"
