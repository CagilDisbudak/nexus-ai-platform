"""Lexical (Elasticsearch) and graph (Neo4j) indexes, the hybrid and GraphRAG strategies, and the code graph
projection (RAG-002, RAG-006, RAG-008, CODE-003), against real Elasticsearch and Neo4j containers."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

import neo4j
import pytest
from sqlalchemy import func, select

from nexus_knowledge.entities import (
    Entity,
    extract_document_entities,
    extract_entities,
    query_entities,
)
from nexus_knowledge.graph_store import GraphChunk, GraphSearcher, score_chunks
from nexus_knowledge.lexical import LexicalChunk, LexicalIndex, LexicalSearcher
from nexus_knowledge.models import CodeDependency, CodeEdge, CodeFile, CodeSymbol
from nexus_knowledge.rebuild import rebuild_graph, rebuild_lexical
from nexus_knowledge.vectors import TenantScope
from tests.conftest import INDEX_PASSWORD, Env, Tenant, create_kb, make_tenant, upload

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "examples" / "rag-benchmark" / "corpus"


# Entity extraction (unit) -------------------------------------------------------------------------------


def test_definitions_acronyms_and_phrases() -> None:
    text = (
        "Changes are approved by the Change Advisory Board (CAB). The CAB meets weekly with the "
        "Chief Risk Officer. Call `update_daily_limit` in accounts.services for AML checks."
    )
    entities = {entity.key: entity for entity in extract_entities(text)}
    assert entities["change advisory board"].aliases == (
        "cab",
    )  # aliases are lookup keys (case-folded)
    assert entities["change advisory board"].mentions == 2  # the acronym counts as a mention
    assert "chief risk officer" in entities
    assert "update_daily_limit" in entities
    assert "accounts.services" in entities
    assert "aml" in entities
    assert "the cab" not in entities  # a sentence-initial article is not part of a name


def test_definitions_apply_across_a_documents_chunks() -> None:
    first, second = extract_document_entities(
        ["Suspicious Activity Report (SAR) filing is mandatory.", "A SAR is filed within 30 days."]
    )
    assert [entity.key for entity in second] == ["suspicious activity report"]
    assert first[0].aliases == ("sar",)


def test_query_entities_include_lowercase_ngrams_and_aliases() -> None:
    keys = query_entities("who chairs the change advisory board (CAB)?")
    assert "change advisory board" in keys
    assert "cab" in keys
    assert "who" not in keys  # stop words never start or end a candidate


def test_graph_scores_follow_the_documented_formula() -> None:
    a, b, c = (str(uuid.UUID(int=n)) for n in (1, 2, 3))
    ranked = score_chunks(
        [(a, "cab", 2), (b, "cab", 1), (b, "change", 1), (c, "board", 5)],
        matched={"cab"},
        neighbors={"change": 4.0, "board": 2.0},
        limit=10,
    )
    # a: 1.0; b: 1.0 + 0.3 x 4/4 = 1.3; c: 0.3 x 2/4 = 0.15
    assert [(str(chunk), score) for chunk, score in ranked] == [(b, 1.3), (a, 1.0), (c, 0.15)]


# Elasticsearch -------------------------------------------------------------------------------------------


@pytest.mark.anyio
async def test_lexical_index_is_tenant_and_knowledge_base_scoped(indexed_env: Env) -> None:
    index = indexed_env.deps.lexical
    assert isinstance(index, LexicalIndex)
    mine = TenantScope(uuid.uuid4(), uuid.uuid4())
    other = TenantScope(uuid.uuid4(), uuid.uuid4())
    kb, kb2 = uuid.uuid4(), uuid.uuid4()
    version = uuid.uuid4()
    text = "Policy control API-SEC-007 limits token lifetimes to 15 minutes."
    chunks = {name: uuid.uuid4() for name in ("mine", "other", "second_kb")}
    index.index_chunks(
        mine,
        knowledge_base_id=kb,
        document_id=uuid.uuid4(),
        version_id=version,
        chunks=[LexicalChunk(chunks["mine"], text, "API security")],
    )
    index.index_chunks(
        other,
        knowledge_base_id=kb,
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        chunks=[LexicalChunk(chunks["other"], text, "API security")],
    )
    index.index_chunks(
        mine,
        knowledge_base_id=kb2,
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        chunks=[LexicalChunk(chunks["second_kb"], text, "")],
    )
    assert [c for c, _ in index.search(mine, [kb], "API-SEC-007", 10)] == [chunks["mine"]]
    assert [c for c, _ in index.search(other, [kb], "API-SEC-007", 10)] == [chunks["other"]]
    assert {c for c, _ in index.search(mine, [kb, kb2], "token lifetimes", 10)} == {
        chunks["mine"],
        chunks["second_kb"],
    }
    assert index.search(mine, [kb], "cafeteria menu", 10) == []
    state = indexed_env.state
    assert isinstance(state.lexical, LexicalSearcher)
    found = await state.lexical.search(mine, [kb], "token lifetime", 10)  # English stemming
    assert [c for c, _ in found] == [chunks["mine"]]
    index.delete_version(mine, version)
    assert index.search(mine, [kb], "API-SEC-007", 10) == []
    assert [c for c, _ in index.search(other, [kb], "API-SEC-007", 10)] == [chunks["other"]]


# Neo4j entity graph --------------------------------------------------------------------------------------


def _entity(key: str, name: str, mentions: int = 1, aliases: tuple[str, ...] = ()) -> Entity:
    return Entity(key, name, aliases, mentions)


@pytest.mark.anyio
async def test_graph_search_is_scoped_and_ranks_mentioning_chunks(indexed_env: Env) -> None:
    graph = indexed_env.deps.graph
    assert graph is not None
    scope, other = TenantScope(uuid.uuid4(), uuid.uuid4()), TenantScope(uuid.uuid4(), uuid.uuid4())
    kb, document, version = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    cab = _entity("change advisory board", "Change Advisory Board", 2, ("CAB",))
    cro = _entity("chief risk officer", "Chief Risk Officer")
    soc = _entity("security operations center", "Security Operations Center")
    chunks = [uuid.uuid4() for _ in range(3)]
    graph.write_version(
        scope,
        knowledge_base_id=kb,
        document_id=document,
        version_id=version,
        chunks=[
            GraphChunk(chunks[0], [cab, cro]),
            GraphChunk(chunks[1], [cro]),
            GraphChunk(chunks[2], [soc]),
        ],
    )
    graph.write_version(
        other,
        knowledge_base_id=kb,
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        chunks=[GraphChunk(uuid.uuid4(), [cab])],
    )
    searcher = indexed_env.state.graph
    assert isinstance(searcher, GraphSearcher)
    result = await searcher.search(scope, [kb], "Who chairs the CAB?", 10)
    assert result.matched_entities == ["Change Advisory Board"]
    assert result.related_entities == ["Chief Risk Officer"]
    # chunk 0 mentions the CAB (1.0) and its neighbor (0.3); chunk 1 only the neighbor (0.3).
    assert result.ranked == [(chunks[0], 1.3), (chunks[1], 0.3)]
    assert (await searcher.search(scope, [uuid.uuid4()], "CAB", 10)).ranked == []
    other_result = await searcher.search(other, [kb], "CAB", 10)
    assert chunks[0] not in {chunk for chunk, _ in other_result.ranked}
    # Replacing the document removes its chunks and the entities only they mentioned.
    graph.delete_document(scope, kb, document)
    assert (await searcher.search(scope, [kb], "security operations center", 10)).ranked == []
    with neo4j.GraphDatabase.driver(
        indexed_env.state.settings.graph_url or "", auth=("neo4j", INDEX_PASSWORD)
    ) as driver:
        records, _, _ = driver.execute_query(
            "MATCH (e:Entity {workspace_id: $ws}) RETURN count(e) AS n",
            {"ws": str(scope.workspace_id)},
        )
    assert records[0]["n"] == 0


# Pipeline, strategies, projection, rebuild ---------------------------------------------------------------


async def _benchmark_kb(env: Env, tenant: Tenant, *names: str) -> dict[str, Any]:
    kb = await create_kb(env, tenant, name="Policies")
    for name in names:
        response = await upload(env, tenant, kb["id"], name, (CORPUS / name).read_bytes())
        assert response.status_code == 201, response.text
    return kb


async def _compare(
    env: Env, tenant: Tenant, question: str, strategies: list[str]
) -> dict[str, Any]:
    response = await env.client.post(
        "/api/v1/knowledge/playground",
        json={
            "workspace_id": str(tenant.workspace_id),
            "question": question,
            "strategies": strategies,
            "top_k": 3,
        },
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    return {item["strategy"]: item for item in response.json()["results"]}


@pytest.mark.anyio
async def test_ingestion_feeds_hybrid_and_graph_strategies(indexed_env: Env) -> None:
    env = indexed_env
    tenant = make_tenant(env.authorizer)
    await _benchmark_kb(
        env,
        tenant,
        "api-security-guidelines.md",
        "change-management-procedure.md",
        "transaction-limits-policy.md",
    )
    catalog = await env.client.get(
        "/api/v1/knowledge/strategies",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert {item["key"]: item["available"] for item in catalog.json()}["hybrid"] is True
    results = await _compare(
        env, tenant, "What does control API-SEC-007 require?", ["hybrid", "graph"]
    )
    hybrid = results["hybrid"]
    assert hybrid["status"] == "answered", hybrid
    assert hybrid["sources"][0]["filename"] == "api-security-guidelines.md"
    assert "bm25" in hybrid["sources"][0]["scores"]
    assert [step["name"] for step in hybrid["steps"]] == ["dense_search", "lexical_search", "fuse"]
    graph = (
        await _compare(env, tenant, "What does the Change Advisory Board approve?", ["graph"])
    )["graph"]
    assert graph["status"] == "answered", graph
    assert "Change Advisory Board" in graph["steps"][0]["detail"]["matched_entities"]
    assert graph["sources"][0]["filename"] == "change-management-procedure.md"
    # Another tenant sees nothing of it.
    stranger = make_tenant(env.authorizer)
    empty = await _compare(env, stranger, "API-SEC-007 Change Advisory Board", ["hybrid", "graph"])
    assert all(item["sources"] == [] for item in empty.values())

    # Rebuilding from PostgreSQL restores both indexes.
    assert env.deps.lexical is not None
    scope = TenantScope(tenant.organization_id, tenant.workspace_id)
    kb_id = uuid.UUID(
        (
            await env.client.get(
                "/api/v1/knowledge/bases",
                params={"workspace_id": str(tenant.workspace_id)},
                headers=tenant.headers,
            )
        ).json()[0]["id"]
    )
    env.deps.lexical.delete_knowledge_base(scope, kb_id)
    assert env.deps.lexical.search(scope, [kb_id], "API-SEC-007", 5) == []
    assert rebuild_lexical(env.state.settings, env.deps.sessions, kb_id) > 0
    assert env.deps.lexical.search(scope, [kb_id], "API-SEC-007", 5) != []
    counts = rebuild_graph(env.state.settings, env.deps.sessions, knowledge_base_id=kb_id)
    assert counts == {"documents": 3, "repositories": 0}


@pytest.mark.anyio
async def test_code_graph_projection_matches_postgresql(indexed_env: Env) -> None:
    env = indexed_env
    tenant = make_tenant(env.authorizer)
    source = ROOT / "examples" / "banking-api"
    shutil.copytree(source, Path(env.state.settings.code_examples_dir) / "banking-api")
    created = await env.client.post(
        "/api/v1/knowledge/repositories",
        json={
            "workspace_id": str(tenant.workspace_id),
            "name": "Banking API",
            "source": {"type": "sample", "name": "banking-api"},
        },
        headers=tenant.headers,
    )
    assert created.status_code == 202, created.text
    repository_id = created.json()["repository"]["id"]
    async with env.state.sessions() as session:
        repo = uuid.UUID(repository_id)
        files = await session.scalar(select(func.count()).where(CodeFile.repository_id == repo))
        symbols = dict(
            (
                await session.execute(
                    select(CodeSymbol.kind, func.count())
                    .where(CodeSymbol.repository_id == repo)
                    .group_by(CodeSymbol.kind)
                )
            ).all()
        )
        edges = dict(
            (
                await session.execute(
                    select(CodeEdge.kind, func.count())
                    .where(CodeEdge.repository_id == repo)
                    .group_by(CodeEdge.kind)
                )
            ).all()
        )
        dependencies = await session.scalar(
            select(
                func.count(func.distinct(CodeDependency.ecosystem + ":" + CodeDependency.name))
            ).where(CodeDependency.repository_id == repo)
        )
        top_level = await session.scalar(
            select(func.count()).where(
                CodeSymbol.repository_id == repo, CodeSymbol.parent_id.is_(None)
            )
        )
    with neo4j.GraphDatabase.driver(
        env.state.settings.graph_url or "", auth=("neo4j", INDEX_PASSWORD)
    ) as driver:

        def count(query: str) -> dict[str, int]:
            records, _, _ = driver.execute_query(
                query, {"repo": repository_id, "ws": str(tenant.workspace_id)}
            )
            return {record["kind"]: record["n"] for record in records}

        labels = count(
            "MATCH (n:Code {repository_id: $repo}) WHERE n.workspace_id = $ws "
            "UNWIND [l IN labels(n) WHERE l <> 'Code'] AS kind RETURN kind, count(*) AS n"
        )
        relationships = count(
            "MATCH (s:Code {repository_id: $repo})-[r]->(:Code) WHERE s.workspace_id = $ws "
            "RETURN type(r) AS kind, count(r) AS n"
        )
    assert labels["Repository"] == 1
    assert labels["File"] == files
    assert labels.get("DatabaseModel", 0) == symbols.get("model", 0) >= 4
    assert labels.get("Endpoint", 0) == symbols.get("endpoint", 0) >= 5
    assert labels.get("Test", 0) == symbols.get("test", 0)
    assert labels.get("Function", 0) == symbols.get("function", 0) + symbols.get("method", 0)
    assert labels["Dependency"] == dependencies
    for kind, number in edges.items():
        extra = (
            files + top_level if kind == "CONTAINS" else 0
        )  # repository → files → top-level symbols
        assert relationships.get(kind, 0) == number + extra, kind
