"""Retrieval strategies through the RAG Playground and the query API (RAG-006, EVAL-001).

Model-based strategies talk to the fake LLM gateway, whose replies are chosen per prompt below; retrieval runs
on real PostgreSQL and Qdrant with the labeled deterministic embedder and reranker.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from typing import Any

import pytest

from nexus_knowledge.retrieval.fusion import max_merge, reciprocal_rank_fusion
from nexus_knowledge.retrieval.model_calls import ModelOutputError, parse_json
from nexus_knowledge.retrieval.strategies import NO_EXTERNAL_RETRIEVAL, STRICT_INSTRUCTIONS
from tests.conftest import Env, Tenant, ask, create_kb, make_tenant, upload

pytestmark = pytest.mark.anyio

DOCUMENTS = {
    "limits.md": b"# Transaction limits\n\nThe daily transfer limit for personal accounts is EUR 1,500. "
    b"Limit increases need approval by the Chief Risk Officer.\n",
    "passwords.md": b"# Passwords\n\nAccounts are locked after five failed login attempts. Passwords "
    b"need at least 14 characters.\n",
    "retention.md": b"# Retention\n\nSecurity audit records are retained for 10 years. Transfer "
    b"records are retained for 7 years.\n",
}
QUESTION = "What is the daily transfer limit for personal accounts?"
_NUMBERED = re.compile(r"^\[(\d+)\] ", re.M)


async def _corpus(env: Env, tenant: Tenant) -> dict[str, Any]:
    kb = await create_kb(env, tenant)
    for filename, content in DOCUMENTS.items():
        response = await upload(env, tenant, kb["id"], filename, content)
        assert response.status_code == 201, response.text
    return kb


async def _compare(
    env: Env, tenant: Tenant, strategies: list[str], question: str = QUESTION, **body: Any
) -> dict[str, Any]:
    payload = {
        "workspace_id": str(tenant.workspace_id),
        "question": question,
        "strategies": strategies,
        "score_threshold": 0.0,
        **body,
    }
    response = await env.client.post(
        "/api/v1/knowledge/playground", json=payload, headers=tenant.headers
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _passages(body: dict[str, Any]) -> dict[int, str]:
    """Numbered passages of a grading prompt: the text between one "[n] " marker and the next."""
    user = body["messages"][1]["content"]
    markers = list(_NUMBERED.finditer(user))
    passages: dict[int, str] = {}
    for index, match in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(user)
        passages[int(match.group(1))] = user[match.end() : end]
    return passages


def _responder(**replies: Callable[[dict[str, Any]], str]) -> Callable[[dict[str, Any]], str]:
    """Route each gateway call by its system prompt."""
    markers = {
        "queries": "You write search queries",
        "rewrite": "were not relevant. Rewrite the question",
        "relevance": "You judge whether retrieved passages are relevant",
        "evaluator": "You are the retrieval evaluator of Corrective RAG",
        "support": "You check whether an answer is supported",
        "answer": "You answer questions for an enterprise knowledge base",
    }

    def respond(body: dict[str, Any]) -> str:
        system = body["messages"][0]["content"]
        for name, marker in markers.items():
            if marker in system:
                return replies[name](body)
        raise AssertionError(f"Unexpected prompt: {system[:80]}")

    return respond


def _by_strategy(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["strategy"]: item for item in result["results"]}


async def test_model_free_strategies_side_by_side(env: Env, tenant: Tenant) -> None:
    await _corpus(env, tenant)
    result = await _compare(env, tenant, ["classic", "rerank", "hybrid", "graph"], top_k=2)
    assert [item["strategy"] for item in result["results"]] == [
        "classic",
        "rerank",
        "hybrid",
        "graph",
    ]
    assert result["embedding_simulated"] is True
    by = _by_strategy(result)

    classic = by["classic"]
    assert classic["status"] == "answered"
    assert classic["sources"][0]["filename"] == "limits.md"
    assert set(classic["sources"][0]["scores"]) == {"dense"}
    assert classic["usage"]["model_calls"] == 0
    assert classic["model"] is None
    assert [step["name"] for step in classic["steps"]] == ["dense_search"]

    rerank = by["rerank"]
    assert rerank["status"] == "answered"
    assert len(rerank["sources"]) == 2
    top = rerank["sources"][0]
    assert top["filename"] == "limits.md"
    assert set(top["scores"]) == {"dense", "rerank"}
    assert top["score"] == top["scores"]["rerank"]
    assert [step["name"] for step in rerank["steps"]] == ["dense_search", "rerank"]
    assert rerank["steps"][1]["detail"]["simulated"] is True
    assert any("deterministic test reranker" in warning for warning in rerank["warnings"])

    for key, code in (("hybrid", "Elasticsearch"), ("graph", "Neo4j")):
        assert by[key]["status"] == "unavailable"
        assert by[key]["error"]["code"] == "strategy_unavailable"
        assert code in by[key]["error"]["detail"]
        assert by[key]["sources"] == []


async def test_strategy_catalog_reports_availability(env: Env, tenant: Tenant) -> None:
    response = await env.client.get(
        "/api/v1/knowledge/strategies",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    catalog = {item["key"]: item for item in response.json()}
    assert list(catalog) == [
        "classic",
        "rerank",
        "multi_query",
        "rag_fusion",
        "hybrid",
        "self_rag",
        "corrective",
        "graph",
    ]
    assert catalog["hybrid"]["available"] is False
    assert catalog["hybrid"]["requires"] == "lexical"
    assert catalog["graph"]["available"] is False
    assert catalog["self_rag"]["available"] is True
    assert catalog["self_rag"]["uses_model"] is True
    assert "not the trained Self-RAG model" in catalog["self_rag"]["description"]


async def test_multi_query_and_rag_fusion_search_model_written_queries(
    env: Env, tenant: Tenant
) -> None:
    await _corpus(env, tenant)
    env.gateway.responder = _responder(
        queries=lambda _body: (
            'Here you go:\n```json\n{"queries": ["daily transfer limit", '
            '"Chief Risk Officer approval", "daily transfer limit"]}\n```'
        )
    )
    result = await _compare(env, tenant, ["multi_query", "rag_fusion"], top_k=3, query_variants=2)
    by = _by_strategy(result)
    for key, merge in (("multi_query", "merge"), ("rag_fusion", "fuse")):
        item = by[key]
        assert item["status"] == "answered", item
        names = [step["name"] for step in item["steps"]]
        assert names == ["generate_queries", "dense_search", "dense_search", "dense_search", merge]
        assert item["steps"][0]["detail"]["queries"] == [
            "daily transfer limit",
            "Chief Risk Officer approval",
        ]
        assert item["retrieval_usage"]["model_calls"] == 1
        assert item["retrieval_usage"]["prompt_tokens"] == 120
        assert item["usage"]["model_calls"] == 1  # extractive answers use no model
        assert item["sources"][0]["filename"] == "limits.md"
    fused = by["rag_fusion"]["sources"]
    assert all(set(source["scores"]) == {"rrf"} for source in fused)
    # The limits document is first in all three lists: 3 / (60 + 1).
    assert fused[0]["scores"]["rrf"] == pytest.approx(3 / 61, abs=1e-4)
    sent = env.gateway.requests[0]
    assert sent["headers"]["authorization"] == f"Bearer {tenant.token}"
    assert sent["body"]["temperature"] == 0.0


async def test_unusable_query_variants_fall_back_to_the_question(env: Env, tenant: Tenant) -> None:
    await _corpus(env, tenant)
    env.gateway.responder = _responder(queries=lambda _body: "I cannot help with that.")
    item = _by_strategy(await _compare(env, tenant, ["multi_query"]))["multi_query"]
    assert item["status"] == "answered"
    assert item["steps"][0] == {
        "name": "generate_queries",
        "detail": {"error": "The reply contains no JSON."},
        "latency_ms": item["steps"][0]["latency_ms"],
    }
    assert [step["name"] for step in item["steps"]][1:] == ["dense_search", "merge"]
    assert any("only the question was searched" in warning for warning in item["warnings"])


def _grade(predicate: Callable[[str], bool], key: str = "relevant") -> Callable[[dict], str]:
    def reply(body: dict[str, Any]) -> str:
        grades = []
        for number, text in _passages(body).items():
            value: Any = predicate(text)
            if key == "grade":
                value = "correct" if value else "incorrect"
            grades.append({"passage": number, key: value})
        return json.dumps({"grades": grades})

    return reply


async def test_self_rag_keeps_relevant_passages_and_checks_support(
    env: Env, tenant: Tenant
) -> None:
    await _corpus(env, tenant)
    env.gateway.responder = _responder(
        relevance=_grade(lambda text: "1,500" in text),
        answer=lambda _body: "The daily transfer limit is EUR 1,500 [1].",
        support=lambda _body: '{"support": "fully", "unsupported": []}',
    )
    item = _by_strategy(await _compare(env, tenant, ["self_rag"], mode="generative"))["self_rag"]
    assert item["status"] == "answered", item
    assert item["answer"] == "The daily transfer limit is EUR 1,500 [1]."
    assert [source["filename"] for source in item["sources"]] == ["limits.md"]
    assert [citation["number"] for citation in item["citations"]] == [1]
    names = [step["name"] for step in item["steps"]]
    assert names == ["dense_search", "grade_relevance", "check_support"]
    grades = item["steps"][1]["detail"]
    assert grades["relevant"] == [1]
    assert len(grades["not_relevant"]) == 2
    assert item["steps"][2]["detail"] == {"attempt": 1, "support": "fully", "unsupported": []}
    assert item["retrieval_usage"]["model_calls"] == 2  # relevance and support reflection
    assert item["answer_usage"]["model_calls"] == 1
    assert item["usage"]["model_calls"] == 3
    assert item["model"]["alias"] == "test-model"


async def test_self_rag_withholds_an_answer_that_fails_the_support_check_twice(
    env: Env, tenant: Tenant
) -> None:
    await _corpus(env, tenant)
    env.gateway.responder = _responder(
        relevance=_grade(lambda text: "1,500" in text),
        answer=lambda _body: "The limit is EUR 9,999 [1].",
        support=lambda _body: '{"support": "none", "unsupported": ["EUR 9,999"]}',
    )
    item = _by_strategy(await _compare(env, tenant, ["self_rag"], mode="generative"))["self_rag"]
    assert item["status"] == "insufficient_evidence"
    assert item["answer"] is None
    assert item["citations"] == []
    supports = [step["detail"] for step in item["steps"] if step["name"] == "check_support"]
    assert [(s["attempt"], s["support"]) for s in supports] == [(1, "none"), (2, "none")]
    assert any("withheld" in warning for warning in item["warnings"])
    answers = [
        request["body"]["messages"][0]["content"]
        for request in env.gateway.requests
        if "You answer questions" in request["body"]["messages"][0]["content"]
    ]
    assert len(answers) == 2
    assert STRICT_INSTRUCTIONS not in answers[0]
    assert answers[1].endswith(STRICT_INSTRUCTIONS)
    # Relevance, support, rejected answer, support again; the final answer is reported separately.
    assert item["retrieval_usage"]["model_calls"] == 4
    assert item["usage"]["model_calls"] == 5


async def test_self_rag_rewrites_the_query_when_nothing_is_relevant(
    env: Env, tenant: Tenant
) -> None:
    await _corpus(env, tenant)
    calls = {"relevance": 0}

    def relevance(body: dict[str, Any]) -> str:
        calls["relevance"] += 1
        if calls["relevance"] == 1:
            return _grade(lambda _text: False)(body)
        return _grade(lambda text: "five failed login attempts" in text)(body)

    env.gateway.responder = _responder(
        relevance=relevance, rewrite=lambda _body: '{"query": "failed login attempts lockout"}'
    )
    item = _by_strategy(
        await _compare(env, tenant, ["self_rag"], question="When is an account locked out?")
    )["self_rag"]
    assert item["status"] == "answered"
    names = [step["name"] for step in item["steps"]]
    assert names == [
        "dense_search",
        "grade_relevance",
        "rewrite_query",
        "dense_search_rewritten",
        "grade_relevance",
    ]
    assert item["steps"][2]["detail"] == {"query": "failed login attempts lockout"}
    assert [source["filename"] for source in item["sources"]] == ["passwords.md"]


async def test_corrective_rag_keeps_only_correct_passages(env: Env, tenant: Tenant) -> None:
    await _corpus(env, tenant)
    env.gateway.responder = _responder(evaluator=_grade(lambda text: "1,500" in text, "grade"))
    item = _by_strategy(await _compare(env, tenant, ["corrective"]))["corrective"]
    assert item["status"] == "answered"
    assert [source["filename"] for source in item["sources"]] == ["limits.md"]
    evaluation = item["steps"][1]
    assert evaluation["name"] == "evaluate_retrieval"
    assert evaluation["detail"]["action"] == "correct"
    assert item["retrieval_usage"]["model_calls"] == 1


async def test_corrective_rag_re_retrieves_when_every_passage_is_incorrect(
    env: Env, tenant: Tenant
) -> None:
    await _corpus(env, tenant)
    calls = {"evaluator": 0}

    def evaluator(body: dict[str, Any]) -> str:
        calls["evaluator"] += 1
        if calls["evaluator"] == 1:
            return _grade(lambda _text: False, "grade")(body)
        return _grade(lambda text: "10 years" in text, "grade")(body)

    env.gateway.responder = _responder(
        evaluator=evaluator,
        rewrite=lambda _body: '{"query": "security audit records retained years"}',
    )
    item = _by_strategy(
        await _compare(env, tenant, ["corrective"], question="How long do we keep login records?")
    )["corrective"]
    assert item["status"] == "answered"
    names = [step["name"] for step in item["steps"]]
    assert names == [
        "dense_search",
        "evaluate_retrieval",
        "rewrite_query",
        "dense_search_rewritten",
        "evaluate_retrieval",
    ]
    assert item["steps"][1]["detail"]["action"] == "incorrect"
    assert item["steps"][2]["detail"] == {
        "query": "security audit records retained years",
        "external_retrieval": "disabled",
    }
    assert NO_EXTERNAL_RETRIEVAL in item["warnings"]
    assert [source["filename"] for source in item["sources"]] == ["retention.md"]
    assert item["retrieval_usage"]["model_calls"] == 3


async def test_gateway_problems_are_reported_per_strategy(env: Env, tenant: Tenant) -> None:
    await _corpus(env, tenant)
    env.gateway.status = 403
    env.gateway.problem = {
        "code": "permission_denied",
        "detail": "Missing permission model:invoke.",
    }
    by = _by_strategy(await _compare(env, tenant, ["classic", "multi_query"]))
    assert by["classic"]["status"] == "answered"
    assert by["multi_query"]["status"] == "error"
    assert by["multi_query"]["error"] == {
        "code": "permission_denied",
        "detail": "Missing permission model:invoke.",
    }


async def test_playground_is_scoped_to_the_callers_workspace(env: Env, tenant: Tenant) -> None:
    kb = await _corpus(env, tenant)
    other = make_tenant(env.authorizer)
    response = await env.client.post(
        "/api/v1/knowledge/playground",
        json={
            "workspace_id": str(other.workspace_id),
            "question": QUESTION,
            "strategies": ["classic"],
            "knowledge_base_ids": [kb["id"]],
        },
        headers=other.headers,
    )
    assert response.status_code == 404
    # Without naming knowledge bases, the other workspace has none: no evidence, no leak.
    result = await _compare(env, other, ["classic", "rerank"])
    assert all(item["status"] == "insufficient_evidence" for item in result["results"])
    assert all(item["sources"] == [] for item in result["results"])
    # Someone in the workspace who may not query gets 403.
    reader = make_tenant(env.authorizer, frozenset({"knowledge:read"}))
    response = await env.client.post(
        "/api/v1/knowledge/playground",
        json={"workspace_id": str(reader.workspace_id), "question": "x", "strategies": ["classic"]},
        headers=reader.headers,
    )
    assert response.status_code == 403
    unknown = await env.client.post(
        "/api/v1/knowledge/playground",
        json={
            "workspace_id": str(tenant.workspace_id),
            "question": "x",
            "strategies": ["classic"],
            "knowledge_base_ids": [str(uuid.uuid4())],
        },
        headers=tenant.headers,
    )
    assert unknown.status_code == 404


async def test_query_api_accepts_a_strategy(env: Env, tenant: Tenant) -> None:
    await _corpus(env, tenant)
    answer = (await ask(env, tenant, QUESTION, strategy="rerank", score_threshold=0.0)).json()
    assert answer["status"] == "answered"
    assert answer["retrieval"]["strategy"] == "rerank"
    assert [step["name"] for step in answer["retrieval"]["steps"]] == ["dense_search", "rerank"]
    assert answer["sources"][0]["filename"] == "limits.md"
    unavailable = await ask(env, tenant, QUESTION, strategy="hybrid")
    assert unavailable.status_code == 409
    assert unavailable.json()["code"] == "strategy_unavailable"


def test_reciprocal_rank_fusion_matches_hand_computed_scores() -> None:
    a, b, c, d = (uuid.UUID(int=n) for n in range(1, 5))
    fused = reciprocal_rank_fusion(
        [[(a, 0.9), (b, 0.8), (c, 0.1)], [(b, 7.0), (a, 3.0), (d, 1.0)]], k=1
    )
    # a: 1/2 + 1/3; b: 1/3 + 1/2 (tie, a was seen first); c and d: 1/4 each (c seen first).
    assert [item for item, _ in fused] == [a, b, c, d]
    assert [score for _, score in fused] == pytest.approx([5 / 6, 5 / 6, 0.25, 0.25])
    fused = reciprocal_rank_fusion([[(a, 1.0), (b, 1.0)], [(c, 1.0)]], k=60)
    assert [item for item, _ in fused] == [a, c, b]  # 1/61, 1/61, 1/62
    merged = max_merge([[(a, 0.2), (b, 0.9)], [(a, 0.7)]])
    assert merged == [(b, 0.9), (a, 0.7)]


def test_model_replies_are_parsed_defensively() -> None:
    assert parse_json('Sure!\n```json\n{"queries": ["x"]}\n```') == {"queries": ["x"]}
    assert parse_json("<think>{not json}</think> [1, 2]") == [1, 2]
    assert parse_json('{broken [3] {"a": 1}') == [3]
    with pytest.raises(ModelOutputError):
        parse_json("no structured data here")


async def test_feature_flags_turn_off_the_playground_and_evaluations(
    env: Env, tenant: Tenant
) -> None:
    """ADR-0039: `rag_playground` and `evaluations` flags gate their APIs."""
    env.authorizer.disabled_features = {"rag_playground", "evaluations"}
    params = {"workspace_id": str(tenant.workspace_id)}

    strategies = await env.client.get(
        "/api/v1/knowledge/strategies", params=params, headers=tenant.headers
    )
    datasets = await env.client.get(
        "/api/v1/knowledge/evaluations/datasets", params=params, headers=tenant.headers
    )

    assert (strategies.status_code, strategies.json()["code"]) == (403, "feature_disabled")
    assert (datasets.status_code, datasets.json()["code"]) == (403, "feature_disabled")
    env.authorizer.disabled_features = set()
    assert (
        await env.client.get("/api/v1/knowledge/strategies", params=params, headers=tenant.headers)
    ).status_code == 200
