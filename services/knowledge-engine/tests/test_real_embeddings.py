"""End-to-end retrieval with the real local embedding model (opt-in: it downloads about 90 MB once).

Run with `NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1` (and optionally `NEXUS_KNOWLEDGE_EMBEDDING_CACHE_DIR`).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from nexus_knowledge.config import DEFAULT_EMBEDDING_MODEL, Settings
from tests.conftest import POLICY, Env, Tenant, ask, create_kb, upload

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.embedding_model,
    pytest.mark.skipif(
        os.environ.get("NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS") != "1",
        reason="Set NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1 to run the real embedding model.",
    ),
]


@pytest.fixture
def settings(
    _migrated_database: None, qdrant_url: str, tmp_path: Path
) -> Settings:  # overrides conftest
    return Settings(
        environment="test",
        embedding_backend="fastembed",
        embedding_cache_dir=os.environ.get("NEXUS_KNOWLEDGE_EMBEDDING_CACHE_DIR"),
        object_store="filesystem",
        filesystem_root=str(tmp_path / "objects"),
        qdrant_url=qdrant_url,
        background_tasks_enabled=False,
        authz_cache_ttl_seconds=0,
    )


@pytest.fixture
async def ready(env: Env, tenant: Tenant) -> dict[str, str]:
    kb = await create_kb(env, tenant, chunking_strategy="markdown")
    response = await upload(env, tenant, kb["id"], "policy.md", POLICY)
    assert response.status_code == 201
    return kb


async def test_semantic_retrieval_and_insufficient_evidence(
    env: Env, tenant: Tenant, ready: dict[str, str]
) -> None:
    kb = (
        await env.client.get(f"/api/v1/knowledge/bases/{ready['id']}", headers=tenant.headers)
    ).json()
    assert kb["embedding"] == {
        "backend": "fastembed",
        "model": DEFAULT_EMBEDDING_MODEL,
        "dimension": 384,
        "simulated": False,
    }
    assert kb["score_threshold"] == 0.35
    # Paraphrased questions: no wording in common with the passages beyond a few words.
    refund = (await ask(env, tenant, "How long until I get my money back for a return?")).json()
    assert refund["status"] == "answered"
    assert "within 14 days" in refund["citations"][0]["passage"]
    assert refund["retrieval"]["embedding_simulated"] is False
    limits = (
        await ask(env, tenant, "What is the maximum daily spending on a company card?")
    ).json()
    assert "5,000 EUR" in limits["citations"][0]["passage"]
    unrelated = (await ask(env, tenant, "Who won the football world cup in 2018?")).json()
    assert unrelated["status"] == "insufficient_evidence"


async def test_token_chunks_use_the_model_tokenizer(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant, chunking_strategy="token", chunk_size=40, chunk_overlap=8)
    await upload(env, tenant, kb["id"], "policy.md", POLICY)
    documents = (
        await env.client.get(
            f"/api/v1/knowledge/bases/{kb['id']}/documents", headers=tenant.headers
        )
    ).json()
    version = documents["results"][0]["current_version"]
    chunks = (
        await env.client.get(
            f"/api/v1/knowledge/versions/{version['id']}/chunks", headers=tenant.headers
        )
    ).json()
    assert chunks["count"] > 2
    assert all(0 < chunk["token_count"] <= 40 for chunk in chunks["results"])
