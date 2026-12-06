"""Worker tasks, the stale-job sweeper, health probes, and the CLI."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from nexus_knowledge import main as main_module
from nexus_knowledge import worker
from nexus_knowledge.cli import main as cli_main
from nexus_knowledge.models import DocumentVersion
from tests.conftest import POLICY, Env, Tenant, create_kb, upload

pytestmark = pytest.mark.anyio


async def test_worker_task_runs_the_pipeline_and_schedules_retries(
    env: Env, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "dependencies", lambda: env.deps)
    env.jobs.run_ingestion = False  # the API only publishes; the task below does the work
    kb = await create_kb(env, tenant)
    response = await upload(env, tenant, kb["id"], "policy.md", POLICY)
    version_id = response.json()["version"]["id"]

    env.store.failing = True
    # Eagerly applied tasks run their retries inline, so the whole retry budget is spent here.
    exhausted = await asyncio.to_thread(
        worker.ingest_version_task.apply, args=[version_id, "corr-1"]
    )
    assert exhausted.result == "failed"
    async with env.state.sessions() as session:
        version = await session.get(DocumentVersion, uuid.UUID(version_id))
        assert version is not None
        assert (version.status, version.error_code, version.attempts) == (
            "failed",
            "temporary_failure",
            5,
        )
    env.store.failing = False
    retried = await env.client.post(
        f"/api/v1/knowledge/versions/{version_id}/retry", headers=tenant.headers
    )
    assert retried.status_code == 202
    done = await asyncio.to_thread(worker.ingest_version_task.apply, args=[version_id, "corr-2"])
    assert done.state == "SUCCESS"
    assert done.result == "ready"
    again = await asyncio.to_thread(worker.ingest_version_task.apply, args=[version_id, "corr-3"])
    assert again.result == "skipped"  # duplicate deliveries do nothing

    document_id = response.json()["document"]["id"]
    deleted = await env.client.delete(
        f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers
    )
    assert deleted.status_code == 204
    purged = await asyncio.to_thread(worker.purge_document_task.apply, args=[document_id])
    assert purged.result is False  # already purged by the inline queue; repeating is safe
    gone = await asyncio.to_thread(worker.purge_knowledge_base_task.apply, args=[kb["id"]])
    assert gone.result is False  # the knowledge base itself was not deleted


async def test_sweeper_requeues_lost_jobs(env: Env, tenant: Tenant) -> None:
    env.jobs.run_ingestion = False
    kb = await create_kb(env, tenant)
    version_id = uuid.UUID(
        (await upload(env, tenant, kb["id"], "policy.md", POLICY)).json()["version"]["id"]
    )
    env.jobs.ingested.clear()
    async with env.state.sessions() as session, session.begin():
        await session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version_id)
            .values(updated_at=datetime.now(UTC) - timedelta(hours=1))
        )
    stop = asyncio.Event()
    task = asyncio.create_task(main_module._requeue_stale(env.state, stop))
    for _ in range(100):
        if env.jobs.ingested:
            break
        await asyncio.sleep(0.05)
    stop.set()
    await task
    assert env.jobs.ingested == [version_id]


async def test_health_probes(env: Env) -> None:
    assert (await env.client.get("/health/live")).json()["status"] == "ok"
    ready = await env.client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok", "qdrant": "ok"}


def test_cli_exports_the_openapi_document(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"
    cli_main(["openapi", "--output", str(output)])
    document = json.loads(output.read_text())
    assert "/api/v1/knowledge/query" in document["paths"]
    assert document["info"]["title"] == "NexusAI Knowledge Engine API"
