"""Upload → ingestion → retrieval with citations, deduplication, versions, retries, and deletion."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from nexus_knowledge.models import Chunk, DocumentVersion, OutboxEvent
from nexus_knowledge.vectors import TenantScope
from tests.conftest import POLICY, Env, Tenant, ask, create_kb, upload

pytestmark = pytest.mark.anyio


async def test_upload_ingest_and_answer_with_citations(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant, name="Policies", chunking_strategy="markdown")
    assert kb["embedding"] == {
        "backend": "deterministic",
        "model": "nexus/deterministic-hashing-v1",
        "dimension": 256,
        "simulated": True,
    }
    assert kb["chunking"] == {
        "strategy": "markdown",
        "size": 1200,
        "overlap": 0,
        "unit": "characters",
        "parent_size": None,
    }

    response = await upload(
        env, tenant, kb["id"], "refund-policy.md", POLICY, title="Refund policy"
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["deduplicated"] is False
    assert (
        result["version"]["status"] == "pending"
    )  # the response is returned before ingestion runs
    document_id = result["document"]["id"]

    document = (
        await env.client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers)
    ).json()
    version = document["current_version"]
    assert version["status"] == "ready"
    assert version["progress"] == 100
    assert version["media_type"] == "text/markdown"
    assert version["chunk_count"] == 3  # one chunk per heading section

    chunks = (
        await env.client.get(
            f"/api/v1/knowledge/versions/{version['id']}/chunks", headers=tenant.headers
        )
    ).json()
    assert [c["section"] for c in chunks["results"]] == [
        "Customer refund policy",
        "Customer refund policy > Card limits",
        "Customer refund policy > Office",
    ]

    answer = (
        await ask(
            env, tenant, "Refunds are issued within how many days after the returned item arrives?"
        )
    ).json()
    assert answer["status"] == "answered"
    assert answer["mode"] == "extractive"
    citation = answer["citations"][0]
    assert citation["document_id"] == document_id
    assert citation["document_title"] == "Refund policy"
    assert citation["version_number"] == 1
    assert citation["section"] == "Customer refund policy"
    assert "within 14 days" in citation["passage"]
    assert uuid.UUID(citation["chunk_id"]) in {uuid.UUID(c["id"]) for c in chunks["results"]}
    assert f"[{citation['number']}]" in answer["answer"]
    assert answer["retrieval"]["embedding_simulated"] is True

    # Audit events for the upload and for the worker's ingestion are in the outbox.
    async with env.state.sessions() as session:
        actions = [
            e.payload["action"] for e in (await session.execute(select(OutboxEvent))).scalars()
        ]
    assert {"knowledge_base.created", "document.uploaded", "document.ingested"} <= set(actions)


async def test_unrelated_question_is_insufficient_evidence(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    await upload(env, tenant, kb["id"], "policy.md", POLICY)
    for mode in ("extractive", "generative"):
        answer = (
            await ask(env, tenant, "Who won the football world cup in 2018?", mode=mode)
        ).json()
        assert answer["status"] == "insufficient_evidence"
        assert answer["answer"] is None
        assert answer["citations"] == []
    assert env.gateway.requests == []  # no model is called without evidence


async def test_empty_workspace_reports_no_ready_documents(env: Env, tenant: Tenant) -> None:
    answer = (await ask(env, tenant, "Anything?")).json()
    assert answer["status"] == "insufficient_evidence"
    assert "No knowledge base in this workspace has ready documents." in answer["warnings"]


async def test_identical_content_is_deduplicated(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    first = await upload(env, tenant, kb["id"], "policy.md", POLICY)
    again = await upload(env, tenant, kb["id"], "copy-of-policy.md", POLICY)
    assert again.status_code == 200
    assert again.json()["deduplicated"] is True
    assert again.json()["document"]["id"] == first.json()["document"]["id"]
    same_version = await env.client.post(
        f"/api/v1/knowledge/documents/{first.json()['document']['id']}/versions",
        files={"file": ("policy.md", POLICY)},
        headers=tenant.headers,
    )
    assert same_version.status_code == 200
    assert same_version.json()["deduplicated"] is True
    assert same_version.json()["version"]["version_number"] == 1
    listing = (
        await env.client.get(
            f"/api/v1/knowledge/bases/{kb['id']}/documents", headers=tenant.headers
        )
    ).json()
    assert listing["count"] == 1
    assert len(env.jobs.ingested) == 1


async def test_changed_document_creates_a_new_current_version(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    first = (await upload(env, tenant, kb["id"], "policy.md", POLICY)).json()
    document_id = first["document"]["id"]
    changed = POLICY.replace(b"within 14 days", b"within 30 days")
    response = await env.client.post(
        f"/api/v1/knowledge/documents/{document_id}/versions",
        files={"file": ("policy.md", changed)},
        headers=tenant.headers,
    )
    assert response.status_code == 201
    assert response.json()["version"]["version_number"] == 2

    document = (
        await env.client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers)
    ).json()
    assert document["current_version"]["version_number"] == 2
    versions = (
        await env.client.get(
            f"/api/v1/knowledge/documents/{document_id}/versions", headers=tenant.headers
        )
    ).json()
    assert [v["version_number"] for v in versions] == [2, 1]

    answer = (
        await ask(
            env, tenant, "Refunds are issued within how many days after the returned item arrives?"
        )
    ).json()
    passages = " ".join(c["passage"] for c in answer["sources"])
    assert "within 30 days" in passages
    assert "within 14 days" not in passages  # superseded versions are never cited
    assert all(c["version_number"] == 2 for c in answer["sources"])
    scope = TenantScope(tenant.organization_id, tenant.workspace_id)
    old_version = uuid.UUID(first["version"]["id"])
    collection = (
        await env.client.get(f"/api/v1/knowledge/bases/{kb['id']}", headers=tenant.headers)
    ).json()
    assert collection["chunk_count"] == document["current_version"]["chunk_count"]
    # Vectors of the superseded version were removed from Qdrant.
    hits = env.index.search(
        "nexus_chunks_deterministic_nexus_deterministic_hashing_v1_256",
        scope,
        knowledge_base_ids=[uuid.UUID(kb["id"])],
        vector=[1.0] + [0.0] * 255,
        limit=50,
        score_threshold=-1.0,
    )
    async with env.state.sessions() as session:
        old_chunk_ids = set(
            (
                await session.execute(select(Chunk.id).where(Chunk.version_id == old_version))
            ).scalars()
        )
    assert old_chunk_ids
    assert not old_chunk_ids & {hit.chunk_id for hit in hits}


async def test_failed_ingestion_is_reported_and_can_be_retried(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    env.store.failing = True
    response = await upload(env, tenant, kb["id"], "policy.md", POLICY)
    version_id = response.json()["version"]["id"]
    async with env.state.sessions() as session:
        version = await session.get(DocumentVersion, uuid.UUID(version_id))
        assert version is not None
        assert version.status == "pending"  # a transient error returns the job to the queue
        assert version.error_code == "retrying"
    # The queue redelivers until the attempt budget is spent.
    for _ in range(5):
        env.jobs.ingest(uuid.UUID(version_id), "test")
    status = (
        await env.client.get(
            f"/api/v1/knowledge/documents/{response.json()['document']['id']}",
            headers=tenant.headers,
        )
    ).json()
    latest = status["latest_version"]
    assert latest["status"] == "failed"
    assert latest["error_code"] == "temporary_failure"
    assert latest["attempts"] == 5
    assert status["current_version"] is None

    env.store.failing = False
    retried = await env.client.post(
        f"/api/v1/knowledge/versions/{version_id}/retry", headers=tenant.headers
    )
    assert retried.status_code == 202
    status = (
        await env.client.get(
            f"/api/v1/knowledge/documents/{response.json()['document']['id']}",
            headers=tenant.headers,
        )
    ).json()
    assert status["current_version"]["status"] == "ready"
    again = await env.client.post(
        f"/api/v1/knowledge/versions/{version_id}/retry", headers=tenant.headers
    )
    assert again.status_code == 409


async def test_documents_without_text_fail_permanently(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    response = await upload(env, tenant, kb["id"], "blank.md", b"   \n\n  ")
    version = response.json()["version"]
    status = (
        await env.client.get(
            f"/api/v1/knowledge/documents/{response.json()['document']['id']}",
            headers=tenant.headers,
        )
    ).json()
    assert status["latest_version"]["status"] == "failed"
    assert status["latest_version"]["error_code"] == "no_text"
    assert status["latest_version"]["attempts"] == 1
    assert version["id"] == status["latest_version"]["id"]


async def test_upload_validation(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant)
    unsupported = await upload(env, tenant, kb["id"], "tool.exe", b"MZ\x90\x00")
    assert unsupported.status_code == 415
    assert unsupported.json()["code"] == "unsupported_type"
    fake_pdf = await upload(env, tenant, kb["id"], "report.pdf", b"not a pdf")
    assert fake_pdf.status_code == 400
    assert fake_pdf.json()["code"] == "content_mismatch"
    binary = await upload(env, tenant, kb["id"], "notes.txt", b"abc\x00def")
    assert binary.json()["code"] == "content_mismatch"
    too_large = await upload(env, tenant, kb["id"], "big.txt", b"a" * (2 * 1_048_576 + 1))
    assert too_large.status_code == 413
    traversal = await upload(env, tenant, kb["id"], "../../etc/passwd.txt", b"root:x:0:0")
    assert traversal.status_code == 201
    assert traversal.json()["version"]["filename"] == "passwd.txt"
    assert env.jobs.ingested == [uuid.UUID(traversal.json()["version"]["id"])]


async def test_deleting_documents_and_knowledge_bases(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant, name="Temporary")
    document_id = (await upload(env, tenant, kb["id"], "policy.md", POLICY)).json()["document"][
        "id"
    ]
    scope = TenantScope(tenant.organization_id, tenant.workspace_id)
    collection = "nexus_chunks_deterministic_nexus_deterministic_hashing_v1_256"
    assert env.index.count(collection, scope) > 0

    deleted = await env.client.delete(
        f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers
    )
    assert deleted.status_code == 204
    assert (
        await env.client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers)
    ).status_code == 404
    assert env.index.count(collection, scope) == 0
    async with env.state.sessions() as session:
        remaining = (await session.execute(select(func.count()).select_from(Chunk))).scalar_one()
    assert remaining == 0
    answer = (await ask(env, tenant, "How long do refunds take?")).json()
    assert answer["status"] == "insufficient_evidence"

    await upload(env, tenant, kb["id"], "policy.md", POLICY)
    assert (
        await env.client.delete(f"/api/v1/knowledge/bases/{kb['id']}", headers=tenant.headers)
    ).status_code == 204
    assert (
        await env.client.get(f"/api/v1/knowledge/bases/{kb['id']}", headers=tenant.headers)
    ).status_code == 404
    assert env.index.count(collection, scope) == 0
    # The name is free again.
    await create_kb(env, tenant, name="Temporary")


async def test_knowledge_base_validation_and_updates(env: Env, tenant: Tenant) -> None:
    bad = await env.client.post(
        "/api/v1/knowledge/bases",
        json={
            "workspace_id": str(tenant.workspace_id),
            "name": "x",
            "chunking_strategy": "fixed",
            "chunk_size": 50,
        },
        headers=tenant.headers,
    )
    assert bad.status_code == 400
    kb = await create_kb(env, tenant, name="Handbook", chunking_strategy="token")
    assert kb["chunking"] == {
        "strategy": "token",
        "size": 200,
        "overlap": 30,
        "unit": "tokens",
        "parent_size": None,
    }
    duplicate = await env.client.post(
        "/api/v1/knowledge/bases",
        json={"workspace_id": str(tenant.workspace_id), "name": "Handbook"},
        headers=tenant.headers,
    )
    assert duplicate.status_code == 409
    updated = await env.client.patch(
        f"/api/v1/knowledge/bases/{kb['id']}",
        json={"score_threshold": 0.4, "description": " Staff "},
        headers=tenant.headers,
    )
    assert updated.json()["score_threshold"] == 0.4
    assert updated.json()["description"] == "Staff"
    rejected = await env.client.patch(
        f"/api/v1/knowledge/bases/{kb['id']}", json={"name": None}, headers=tenant.headers
    )
    assert rejected.status_code == 400
    listing = (
        await env.client.get(
            "/api/v1/knowledge/bases",
            params={"workspace_id": str(tenant.workspace_id)},
            headers=tenant.headers,
        )
    ).json()
    assert [item["name"] for item in listing] == ["Handbook"]
