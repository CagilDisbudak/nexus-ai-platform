"""Code-aware and parent-child chunking (RAG-004), as units and through ingestion and retrieval."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select

from nexus_knowledge.chunking import ChunkingConfig, RegexTokenizer, chunk_document
from nexus_knowledge.code_chunking import code_headings
from nexus_knowledge.extraction import extract
from nexus_knowledge.models import Chunk, KnowledgeBase
from nexus_knowledge.vectors import TenantScope
from tests.conftest import Env, Tenant, ask, create_kb, upload

PYTHON = b'''"""Accounts."""
import decimal


# Limits are enforced per calendar day.
class Account:
    """A bank account."""

    def deposit(self, amount):
        self.balance += amount
        return self.balance

    @property
    def available(self):
        return self.balance - self.reserved

    def withdraw(self, amount):
        if amount > self.daily_limit_remaining():
            raise ValueError("daily limit exceeded")
        self.balance -= amount
        return self.balance


def daily_limit_status(account):
    """Remaining daily limit of an account."""
    return account.daily_limit - account.used_today
'''

TYPESCRIPT = b"""import { Router } from "express";

export class LimitService {
  constructor(private readonly store: Store) {}

  async remaining(accountId: string): Promise<number> {
    const account = await this.store.get(accountId);
    return account.dailyLimit - account.usedToday;
  }
}

export function formatLimit(value: number): string {
  return value.toFixed(2);
}
"""

JAVA = b"""package bank;

public class LimitController {
    private final LimitService service;

    public LimitController(LimitService service) {
        this.service = service;
    }

    public long remaining(String accountId) {
        return service.remaining(accountId);
    }
}
"""


def _chunks(media_type: str, source: bytes, size: int) -> list[Any]:
    document = extract(media_type, source, max_pages=1, max_characters=100_000)
    return chunk_document(
        document, ChunkingConfig("code", size, 0), RegexTokenizer(), media_type=media_type
    )


def test_code_headings_name_enclosing_definitions() -> None:
    text = PYTHON.decode()
    names = [name for _, name in code_headings("python", text)]
    assert names == [
        "Account",
        "Account.deposit",
        "Account.available",
        "Account.withdraw",
        "daily_limit_status",
    ]
    assert [name for _, name in code_headings("typescript", TYPESCRIPT.decode())] == [
        "LimitService",
        "LimitService.constructor",
        "LimitService.remaining",
        "formatLimit",
    ]
    assert [name for _, name in code_headings("java", JAVA.decode())] == [
        "LimitController",
        "LimitController.LimitController",
        "LimitController.remaining",
    ]


def test_python_chunks_follow_definition_boundaries() -> None:
    drafts = _chunks("text/x-python", PYTHON, 200)
    texts = [draft.text for draft in drafts]
    assert len(drafts) > 1
    assert all(len(text) <= 200 for text in texts)
    # Chunks start at definitions, and no definition is cut in half (small neighbors may share a chunk).
    source = PYTHON.decode()
    for definition in ("def deposit", "@property", "def withdraw", "def daily_limit_status"):
        start = source.index(definition)
        end = source.find("\n\n", start)
        whole = source[start : end if end != -1 else len(source)].rstrip()
        assert sum(whole in text for text in texts) == 1, definition
    withdraw = next(d for d in drafts if d.text.startswith("def withdraw"))
    assert withdraw.section == "Account.withdraw"
    assert any(d.text.startswith("def daily_limit_status(account):") for d in drafts)
    # The comment above the class stays with the class header.
    header = next(d for d in drafts if "class Account:" in d.text)
    assert "# Limits are enforced per calendar day.\nclass Account:" in header.text
    # Chunks are exact spans of the source, so offsets point at the right lines.
    assert all(source[d.start : d.end] == d.text for d in drafts)


def test_small_files_stay_whole_and_other_languages_split_at_members() -> None:
    whole = _chunks("text/x-python", PYTHON, 4000)
    assert len(whole) == 1
    typescript = _chunks("text/x-typescript", TYPESCRIPT, 200)
    assert any(d.text.startswith("async remaining(accountId: string)") for d in typescript)
    assert any(d.section == "formatLimit" for d in typescript)
    java = _chunks("text/x-java", JAVA, 200)
    assert any(d.text.startswith("public long remaining(") for d in java)


def test_code_strategy_falls_back_to_headings_for_documents() -> None:
    document = extract(
        "text/markdown",
        b"# Limits\n\nDaily limits apply.\n\n## Changes\n\nChanges need approval.",
        max_pages=1,
        max_characters=10_000,
    )
    drafts = chunk_document(
        document, ChunkingConfig("code", 200, 0), RegexTokenizer(), media_type="text/markdown"
    )
    assert [d.section for d in drafts] == ["Limits", "Limits > Changes"]


def test_parent_child_parents_precede_their_children() -> None:
    text = (
        "# Policy\n\n"
        + "Limits apply daily. " * 40
        + "\n\n## Changes\n\n"
        + "Changes need approval. " * 30
    )
    document = extract("text/markdown", text.encode(), max_pages=1, max_characters=100_000)
    drafts = chunk_document(
        document, ChunkingConfig("parent_child", 200, 20, parent_size=600), RegexTokenizer()
    )
    parents = [i for i, d in enumerate(drafts) if d.kind == "parent"]
    children = [d for d in drafts if d.kind == "child"]
    assert parents
    assert children
    assert all(d.parent is None for d in drafts if d.kind == "parent")
    for draft in children:
        assert draft.parent is not None
        assert draft.parent in parents
        parent = drafts[draft.parent]
        assert parent.start <= draft.start
        assert draft.end <= parent.end
        assert drafts.index(draft) > draft.parent
        assert len(draft.text) <= 200
    assert all(len(drafts[i].text) <= 600 for i in parents)
    # Every parent has at least one child.
    assert {d.parent for d in children} == set(parents)


@pytest.mark.parametrize(
    ("config", "message"),
    [
        (ChunkingConfig("parent_child", 400, 50, parent_size=500), "twice the chunk size"),
        (ChunkingConfig("parent_child", 400, 50, parent_size=20_000), "16000"),
        (ChunkingConfig("recursive", 400, 50, parent_size=1600), "only to the parent-child"),
    ],
)
def test_parent_size_is_validated(config: ChunkingConfig, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        config.validate()


POLICY = (
    "# Transaction limits\n\n"
    + "The daily transfer limit for personal accounts is EUR 1,500 per calendar day. " * 3
    + "\n\nLimit increases need approval by the Chief Risk Officer and are audited. " * 3
    + "\n\n## Monitoring\n\n"
    + "The Security Operations Center reviews limit changes every week. " * 4
).encode()


@pytest.mark.anyio
async def test_parent_child_retrieval_returns_the_parent_with_the_matched_child(
    env: Env, tenant: Tenant
) -> None:
    invalid = await env.client.post(
        "/api/v1/knowledge/bases",
        json={
            "workspace_id": str(tenant.workspace_id),
            "name": "too small",
            "chunking_strategy": "parent_child",
            "chunk_size": 400,
            "parent_chunk_size": 500,
        },
        headers=tenant.headers,
    )
    assert invalid.status_code == 400
    kb = await create_kb(
        env, tenant, chunking_strategy="parent_child", chunk_size=150, chunk_overlap=0,
        parent_chunk_size=900,
    )  # fmt: skip
    assert kb["chunking"] == {
        "strategy": "parent_child",
        "size": 150,
        "overlap": 0,
        "unit": "characters",
        "parent_size": 900,
    }
    response = await upload(env, tenant, kb["id"], "limits.md", POLICY)
    assert response.status_code == 201, response.text
    document_id = response.json()["document"]["id"]
    document = (
        await env.client.get(f"/api/v1/knowledge/documents/{document_id}", headers=tenant.headers)
    ).json()
    version = document["current_version"]
    assert version["status"] == "ready"
    async with env.state.sessions() as session:
        kinds = dict(
            (await session.execute(select(Chunk.kind, func.count()).group_by(Chunk.kind))).all()
        )
        collection = (
            await session.execute(
                select(KnowledgeBase.collection).where(KnowledgeBase.id == kb["id"])
            )
        ).scalar_one()
    assert set(kinds) == {"parent", "child"}
    assert version["chunk_count"] == kinds["child"]  # only children are searchable
    vectors = env.index.count(collection, TenantScope(tenant.organization_id, tenant.workspace_id))
    assert vectors == kinds["child"]

    answer = (
        await ask(env, tenant, "Who approves limit increases?", top_k=2, score_threshold=0.0)
    ).json()
    assert answer["status"] == "answered"
    top = answer["sources"][0]
    assert top["matched_passage"] is not None
    assert top["matched_passage"] in top["passage"]
    assert len(top["passage"]) > len(top["matched_passage"])
    assert len({source["chunk_id"] for source in answer["sources"]}) == len(answer["sources"])


@pytest.mark.anyio
async def test_source_files_are_indexed_with_symbol_sections(env: Env, tenant: Tenant) -> None:
    kb = await create_kb(env, tenant, chunking_strategy="code", chunk_size=300)
    response = await upload(env, tenant, kb["id"], "accounts.py", PYTHON)
    assert response.status_code == 201, response.text
    answer = (
        await ask(
            env, tenant, "daily_limit_status remaining daily limit", score_threshold=0.0, top_k=3
        )
    ).json()
    assert answer["status"] == "answered"
    sections = [source["section"] for source in answer["sources"]]
    assert "daily_limit_status" in sections
    best = next(s for s in answer["sources"] if s["section"] == "daily_limit_status")
    assert best["passage"].startswith("def daily_limit_status(account):")
