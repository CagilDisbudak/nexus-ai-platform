"""RAG evaluation through the API and the worker (EVAL-002 to EVAL-004, Phase 7 acceptance criteria 1 and 3).

The bundled benchmark (`examples/rag-benchmark`) is installed through the API and evaluated by the real runner
with the labeled deterministic embedder and reranker; model calls go to the fake gateway.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update

from nexus_knowledge.evaluation import metrics, runner
from nexus_knowledge.evaluation.scoring import DETERMINISTIC_METRICS
from nexus_knowledge.models import EvaluationResult, EvaluationRun, OutboxEvent
from tests.conftest import Env, Tenant, create_kb, make_tenant

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[3]
API = "/api/v1/knowledge/evaluations"
sys.path.insert(0, str(ROOT / "scripts"))
import rag_eval  # noqa: E402


def _items(count: int = 2) -> list[dict[str, Any]]:
    return [
        {
            "question": f"What is the daily transfer limit {n}?",
            "expected_answer": "EUR 1,500.",
            "relevant_documents": ["limits.md"],
            "expected_evidence": ["EUR 1,500"],
            "metadata": {"type": "factual"},
        }
        for n in range(count)
    ]


async def _sample(env: Env, tenant: Tenant) -> dict[str, Any]:
    examples = Path(env.state.settings.code_examples_dir)
    examples.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        ROOT / "examples" / "rag-benchmark", examples / "rag-benchmark", dirs_exist_ok=True
    )
    response = await env.client.post(
        f"{API}/samples/banking-policies",
        json={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _start(env: Env, tenant: Tenant, **body: Any) -> dict[str, Any]:
    response = await env.client.post(
        f"{API}/runs",
        json={"workspace_id": str(tenant.workspace_id), **body},
        headers=tenant.headers,
    )
    assert response.status_code == 202, response.text
    return dict(response.json())


async def _get(env: Env, tenant: Tenant, path: str, **params: Any) -> Any:
    response = await env.client.get(f"{API}{path}", params=params, headers=tenant.headers)
    assert response.status_code == 200, response.text
    return response.json() if "json" in response.headers["content-type"] else response.text


async def _results(env: Env, tenant: Tenant, run_id: str) -> list[dict[str, Any]]:
    page = await _get(env, tenant, f"/runs/{run_id}/results", limit=500)
    return list(page["results"])


async def test_dataset_lifecycle_and_imports(env: Env, tenant: Tenant) -> None:
    response = await env.client.post(
        f"{API}/datasets",
        json={"workspace_id": str(tenant.workspace_id), "name": "Limits", "items": _items(2)},
        headers=tenant.headers,
    )
    assert response.status_code == 201, response.text
    dataset = response.json()
    assert dataset["item_count"] == 2
    assert dataset["source"] == "manual"
    duplicate = await env.client.post(
        f"{API}/datasets",
        json={"workspace_id": str(tenant.workspace_id), "name": "Limits"},
        headers=tenant.headers,
    )
    assert duplicate.status_code == 409

    added = await env.client.post(
        f"{API}/datasets/{dataset['id']}/items", json={"items": _items(1)}, headers=tenant.headers
    )
    assert added.status_code == 201
    items = await _get(env, tenant, f"/datasets/{dataset['id']}/items")
    assert items["count"] == 3
    assert [item["position"] for item in items["results"]] == [1, 2, 3]
    removed = await env.client.delete(
        f"{API}/datasets/{dataset['id']}/items/{items['results'][0]['id']}", headers=tenant.headers
    )
    assert removed.status_code == 204
    renamed = await env.client.patch(
        f"{API}/datasets/{dataset['id']}", json={"name": "Limit questions"}, headers=tenant.headers
    )
    assert renamed.json()["name"] == "Limit questions"
    assert renamed.json()["item_count"] == 2

    jsonl = "\n".join(json.dumps(item) for item in _items(3)).encode()
    csv_file = (
        b"question,expected_answer,relevant_documents,expected_evidence,metadata\n"
        b'Who approves?,The Chief Risk Officer.,limits.md|policy.md,Chief Risk Officer,"{""type"": ""factual""}"\n'
    )
    for filename, content, count, fmt in (
        ("items.jsonl", jsonl, 3, "jsonl"),
        ("items.csv", csv_file, 1, "csv"),
        ("items.json", json.dumps(_items(2)).encode(), 2, "json"),
    ):
        imported = await env.client.post(
            f"{API}/datasets/import",
            data={"workspace_id": str(tenant.workspace_id), "name": f"Imported {fmt}"},
            files={"file": (filename, content)},
            headers=tenant.headers,
        )
        assert imported.status_code == 201, imported.text
        assert imported.json()["imported"] == count
        assert imported.json()["format"] == fmt
    csv_dataset = next(
        d
        for d in (await _get(env, tenant, "/datasets", workspace_id=str(tenant.workspace_id)))[
            "results"
        ]
        if d["name"] == "Imported csv"
    )
    csv_items = await _get(env, tenant, f"/datasets/{csv_dataset['id']}/items")
    assert csv_items["results"][0]["relevant_documents"] == ["limits.md", "policy.md"]
    assert csv_items["results"][0]["metadata"] == {"type": "factual"}

    invalid = await env.client.post(
        f"{API}/datasets/import",
        data={"workspace_id": str(tenant.workspace_id), "name": "Broken"},
        files={"file": ("items.jsonl", b'{"question": ""}\nnot json\n')},
        headers=tenant.headers,
    )
    assert invalid.status_code == 400
    problem = invalid.json()
    assert problem["code"] == "invalid_rows"
    assert len(problem["errors"]) == 2
    deleted = await env.client.delete(f"{API}/datasets/{dataset['id']}", headers=tenant.headers)
    assert deleted.status_code == 204
    gone = await env.client.get(f"{API}/datasets/{dataset['id']}", headers=tenant.headers)
    assert gone.status_code == 404
    async with env.state.sessions() as session:
        actions = (await session.scalars(select(OutboxEvent.payload))).all()
    names = {event["action"] for event in actions}
    assert {
        "evaluation.dataset_created",
        "evaluation.dataset_updated",
        "evaluation.dataset_imported",
        "evaluation.dataset_deleted",
    } <= names


def _queries(body: dict[str, Any]) -> str:
    question = body["messages"][1]["content"].removeprefix("Question: ")
    return json.dumps({"queries": [question.replace("?", ""), "policy " + question]})


async def test_sample_benchmark_run_compares_four_strategies_and_exports_reproduce_it(
    env: Env, tenant: Tenant, tmp_path: Path
) -> None:
    """Acceptance criteria 1 and 3: four strategies on the reproducible dataset; exports match the API."""
    sample = await _sample(env, tenant)
    assert sample["knowledge_base_created"] is True
    assert len(sample["documents"]) == 10
    assert sample["dataset"]["item_count"] == 30
    again = await _sample(env, tenant)  # idempotent
    assert again["knowledge_base_created"] is False
    assert again["dataset_created"] is False
    assert all(document["deduplicated"] for document in again["documents"])

    env.gateway.responder = _queries
    run = await _start(
        env,
        tenant,
        dataset_id=sample["dataset"]["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic", "rerank", "multi_query", "rag_fusion"],
        top_k=5,
        score_threshold=0.0,
    )
    assert run["status"] == "queued"
    assert run["progress"]["total"] == 120
    assert run["config"]["embedding_simulated"] is True
    assert run["warnings"] == []  # every relevant document reference resolved
    assert env.jobs.evaluations == [uuid.UUID(run["id"])]
    issued = env.delegations.issued[0]
    assert issued["scopes"] == ["knowledge:query", "model:invoke"]  # multi-query calls a model
    assert issued["reference"] == f"evaluation_run:{run['id']}"

    assert await env.evaluate(run["id"]) == "completed"
    finished = await _get(env, tenant, f"/runs/{run['id']}")
    assert finished["status"] == "completed"
    assert finished["progress"] == {
        "completed": 120,
        "failed": 0,
        "total": 120,
        "percent": 100.0,
        "by_strategy": [
            {"strategy": key, "completed": 30, "errors": 0}
            for key in ("classic", "rerank", "multi_query", "rag_fusion")
        ],
    }
    assert finished["delegation_expires_at"] is None  # the token is deleted when the run ends
    summary = {entry["strategy"]: entry for entry in finished["summary"]["strategies"]}
    assert list(summary) == ["classic", "rerank", "multi_query", "rag_fusion"]
    for entry in summary.values():
        assert entry["ok"] == 30
        # 27 answerable items have relevant documents and evidence; 3 unanswerable ones do not.
        assert entry["metrics"]["recall_at_k"]["defined"] == 27
        assert 0.0 <= entry["metrics"]["recall_at_k"]["mean"] <= 1.0
        assert entry["latency_ms"]["p50"] is not None
    assert summary["classic"]["model_calls"] == 0
    assert summary["multi_query"]["model_calls"] == 30
    assert summary["multi_query"]["prompt_tokens"] == 30 * 120

    results = await _results(env, tenant, run["id"])
    assert len(results) == 120
    # Stored metrics equal an independent computation from the stored ranked documents and labels.
    for result in results:
        expected = result["expected"]
        relevant = set(expected["relevant_keys"])
        ranking = metrics.document_ranking([p["document_id"] for p in result["ranked"]], 5)
        assert result["metrics"]["recall_at_k"] == metrics.recall_at_k(ranking, relevant, 5)
        assert result["metrics"]["ndcg_at_k"] == metrics.ndcg_at_k(ranking, relevant, 5)
        assert result["metrics"]["evidence_recall"] == metrics.evidence_recall(
            [p["text"] for p in result["ranked"]][:5], expected["expected_evidence"]
        )
        assert all(p["relevant"] == (p["document_id"] in relevant) for p in result["ranked"])
        assert result["answer_status"] in {"answered", "insufficient_evidence"}
    unanswerable = [r for r in results if r["expected"]["metadata"]["type"] == "unanswerable"]
    assert len(unanswerable) == 12
    assert all(r["metrics"]["precision_at_k"] is None for r in unanswerable)

    # Exports reproduce the displayed results exactly.
    raw = await env.client.get(f"{API}/runs/{run['id']}/export", headers=tenant.headers)
    assert raw.status_code == 200
    assert raw.headers["content-disposition"].endswith(f'evaluation-run-{run["id"]}.json"')
    exported = raw.json()
    assert exported["format_version"] == 1
    assert exported["summary"] == finished["summary"]
    assert exported["results"] == results
    assert len(exported["dataset"]["items"]) == 30
    assert {d["kind"] for d in exported["metric_definitions"]} == {
        "deterministic",
        "llm_as_a_judge",
        "operational",
    }
    table = list(
        csv.DictReader(
            io.StringIO(await _get(env, tenant, f"/runs/{run['id']}/export", format="csv"))
        )
    )
    assert len(table) == 120
    by_key = {(r["position"], r["strategy"]): r for r in results}
    for row in table:
        result = by_key[(int(row["position"]), row["strategy"])]
        for key in DETERMINISTIC_METRICS:
            value = result["metrics"][key]
            assert row[key] == ("" if value is None else repr(value))
        assert row["ranked_documents"] == ";".join(p["filename"] for p in result["ranked"])
        assert row["cost_usd"] == result["cost_usd"]

    path = tmp_path / "export.json"
    path.write_bytes(raw.content)
    assert rag_eval.verify(str(path)) == 0
    tampered = json.loads(raw.content)
    first_ok = next(r for r in tampered["results"] if r["metrics"]["recall_at_k"] is not None)
    first_ok["metrics"]["recall_at_k"] = 0.123
    path.write_text(json.dumps(tampered))
    assert rag_eval.verify(str(path)) == 1
    assert rag_eval.verify_export(tampered)[0].startswith(f"item {first_ok['position']}")


async def test_a_crashed_worker_resumes_without_duplicates(
    env: Env, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = await _sample(env, tenant)
    run = await _start(
        env,
        tenant,
        dataset_id=sample["dataset"]["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic", "rerank"],
    )
    real_store = runner._store
    stored = {"count": 0}

    async def dying_store(deps: Any, run_id: uuid.UUID, record: dict[str, Any]) -> None:
        if stored["count"] == 7:
            raise RuntimeError("worker killed")
        stored["count"] += 1
        await real_store(deps, run_id, record)

    monkeypatch.setattr(runner, "_store", dying_store)
    with pytest.raises(RuntimeError, match="worker killed"):
        await env.evaluate(run["id"])
    monkeypatch.setattr(runner, "_store", real_store)
    # The run is still "running" with a fresh heartbeat: another worker must not take it yet.
    assert await env.evaluate(run["id"]) == "skipped"
    async with env.state.sessions() as session, session.begin():
        await session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == uuid.UUID(run["id"]))
            .values(heartbeat_at=func.now() - func.make_interval(0, 0, 0, 0, 1))
        )
    assert await env.evaluate(run["id"]) == "completed"
    async with env.state.sessions() as session:
        count = await session.scalar(
            select(func.count()).where(EvaluationResult.run_id == uuid.UUID(run["id"]))
        )
    assert count == 60
    assert (await _get(env, tenant, f"/runs/{run['id']}"))["progress"]["completed"] == 60

    # A time budget that runs out releases the run for a new task, which continues it.
    second = await _start(
        env,
        tenant,
        dataset_id=sample["dataset"]["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic"],
    )
    assert await env.evaluate(second["id"], budget_seconds=0.0) == "continue"
    assert (await _get(env, tenant, f"/runs/{second['id']}"))["status"] == "queued"
    assert await env.evaluate(second["id"]) == "completed"


async def test_cancel_resume_and_revoked_delegations(env: Env, tenant: Tenant) -> None:
    sample = await _sample(env, tenant)
    body = {
        "dataset_id": sample["dataset"]["id"],
        "knowledge_base_ids": [sample["knowledge_base_id"]],
        "strategies": ["classic"],
    }
    run = await _start(env, tenant, **body)
    cancelled = await env.client.post(f"{API}/runs/{run['id']}/cancel", headers=tenant.headers)
    assert cancelled.json()["status"] == "cancelled"
    assert await env.evaluate(run["id"]) == "skipped"
    other_member = make_tenant(env.authorizer)
    env.authorizer.principals[other_member.token].workspaces[tenant.workspace_id] = "internal"
    env.authorizer.principals[other_member.token].organization_id = tenant.organization_id
    refused = await env.client.post(f"{API}/runs/{run['id']}/resume", headers=other_member.headers)
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_run_requester"
    resumed = await env.client.post(f"{API}/runs/{run['id']}/resume", headers=tenant.headers)
    assert resumed.json()["status"] == "queued"
    assert await env.evaluate(run["id"]) == "completed"

    revoked = await _start(env, tenant, **body)
    env.delegations.revoke_all()  # the requester logged out: the control plane refuses the token
    assert await env.evaluate(revoked["id"]) == "failed"
    failed = await _get(env, tenant, f"/runs/{revoked['id']}")
    assert failed["error"]["code"] == "delegation_revoked"
    assert failed["progress"]["completed"] == 0
    resumed = await env.client.post(f"{API}/runs/{revoked['id']}/resume", headers=tenant.headers)
    assert resumed.status_code == 200
    assert await env.evaluate(revoked["id"]) == "completed"
    async with env.state.sessions() as session:
        actions = [
            event["action"] for event in (await session.scalars(select(OutboxEvent.payload))).all()
        ]
    for action in (
        "evaluation.run_created",
        "evaluation.run_cancelled",
        "evaluation.run_resumed",
        "evaluation.run_failed",
        "evaluation.run_completed",
    ):
        assert action in actions


async def test_judge_metrics_are_labeled_and_simulated_judges_give_no_scores(
    env: Env, tenant: Tenant
) -> None:
    sample = await _sample(env, tenant)
    dataset = (
        await env.client.post(
            f"{API}/datasets",
            json={
                "workspace_id": str(tenant.workspace_id),
                "name": "Two questions",
                "items": [
                    {
                        "question": "Who approves an increase of a daily limit cap?",
                        "relevant_documents": ["transaction-limits-policy.md"],
                        "expected_evidence": ["Chief Risk Officer"],
                    },
                    {"question": "What does the cafeteria serve on Fridays?"},
                ],
            },
            headers=tenant.headers,
        )
    ).json()

    def respond(body: dict[str, Any]) -> str:
        system = body["messages"][0]["content"]
        if "evaluation judge" in system:
            return json.dumps(
                {
                    "answer_relevance": 5,
                    "claims": [
                        {"claim": "a", "supported": True},
                        {"claim": "b", "supported": False},
                    ],
                    "relevant_passages": [1],
                }
            )
        return "The Chief Risk Officer approves it [1]."

    env.gateway.responder = respond
    run = await _start(
        env,
        tenant,
        dataset_id=dataset["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic"],
        mode="generative",
        judge_model="judge-model",
        top_k=3,
        score_threshold=0.0,
    )
    assert await env.evaluate(run["id"]) == "completed"
    results = await _results(env, tenant, run["id"])
    judged = results[0]["judge"]
    assert judged["method"] == "llm_as_a_judge"
    assert judged["requested_model"] == "judge-model"
    assert judged["simulated"] is False
    assert judged["metrics"]["answer_relevance"] == 1.0  # (5 - 1) / 4
    assert judged["metrics"]["faithfulness"] == 0.5  # 1 of 2 claims supported
    assert judged["metrics"]["context_relevance"] == pytest.approx(1 / 3)  # 1 of 3 passages
    assert results[0]["answer_model"]["alias"] == "test-model"
    summary = (await _get(env, tenant, f"/runs/{run['id']}"))["summary"]["strategies"][0]
    assert summary["judge"]["method"] == "llm_as_a_judge"
    assert summary["judge"]["models"] == ["test-model"]
    assert summary["judge"]["metrics"]["faithfulness"]["defined"] >= 1

    env.gateway.simulated = True
    run = await _start(
        env,
        tenant,
        dataset_id=dataset["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic"],
        mode="generative",
        judge_model="judge-model",
    )
    assert await env.evaluate(run["id"]) == "completed"
    simulated = (await _results(env, tenant, run["id"]))[0]
    assert simulated["judge"]["simulated"] is True
    assert set(simulated["judge"]["metrics"].values()) == {None}
    assert simulated["usage_simulated"] is True


async def test_unavailable_strategies_become_error_results(env: Env, tenant: Tenant) -> None:
    sample = await _sample(env, tenant)
    run = await _start(
        env,
        tenant,
        dataset_id=sample["dataset"]["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic", "hybrid"],
    )
    assert await env.evaluate(run["id"]) == "completed"
    summary = {
        e["strategy"]: e
        for e in (await _get(env, tenant, f"/runs/{run['id']}"))["summary"]["strategies"]
    }
    assert summary["classic"]["ok"] == 30
    assert summary["hybrid"]["errors"] == 30
    assert summary["hybrid"]["error_codes"] == {"strategy_unavailable": 30}


async def test_evaluations_are_scoped_and_permission_checked(env: Env, tenant: Tenant) -> None:
    sample = await _sample(env, tenant)
    run = await _start(
        env,
        tenant,
        dataset_id=sample["dataset"]["id"],
        knowledge_base_ids=[sample["knowledge_base_id"]],
        strategies=["classic"],
    )
    other = make_tenant(env.authorizer)
    dataset_id = sample["dataset"]["id"]
    for method, path in (
        ("get", f"/datasets/{dataset_id}"),
        ("get", f"/datasets/{dataset_id}/items"),
        ("patch", f"/datasets/{dataset_id}"),
        ("delete", f"/datasets/{dataset_id}"),
        ("get", f"/runs/{run['id']}"),
        ("get", f"/runs/{run['id']}/results"),
        ("get", f"/runs/{run['id']}/export"),
        ("post", f"/runs/{run['id']}/cancel"),
        ("post", f"/runs/{run['id']}/resume"),
        ("delete", f"/runs/{run['id']}"),
    ):
        kwargs: dict[str, Any] = {"json": {}} if method == "patch" else {}
        response = await getattr(env.client, method)(
            f"{API}{path}", headers=other.headers, **kwargs
        )
        assert response.status_code == 404, (method, path, response.status_code)
    listed = await _get(env, other, "/runs", workspace_id=str(other.workspace_id))
    assert listed["count"] == 0
    # A run in the other workspace cannot use this workspace's dataset or knowledge base.
    foreign = await env.client.post(
        f"{API}/runs",
        json={
            "workspace_id": str(other.workspace_id),
            "dataset_id": dataset_id,
            "knowledge_base_ids": [sample["knowledge_base_id"]],
            "strategies": ["classic"],
        },
        headers=other.headers,
    )
    assert foreign.status_code == 404
    reader = make_tenant(env.authorizer, frozenset({"evaluation:read", "knowledge:query"}))
    forbidden = await env.client.post(
        f"{API}/datasets",
        json={"workspace_id": str(reader.workspace_id), "name": "x"},
        headers=reader.headers,
    )
    assert forbidden.status_code == 403
    no_model = make_tenant(
        env.authorizer,
        frozenset(
            {
                "evaluation:read",
                "evaluation:manage",
                "knowledge:query",
                "knowledge:read",
                "knowledge:manage",
            }
        ),
    )
    own = (
        await env.client.post(
            f"{API}/datasets",
            json={"workspace_id": str(no_model.workspace_id), "name": "d", "items": _items(1)},
            headers=no_model.headers,
        )
    ).json()
    kb = await create_kb(env, no_model)
    refused = await env.client.post(
        f"{API}/runs",
        json={
            "workspace_id": str(no_model.workspace_id),
            "dataset_id": own["id"],
            "knowledge_base_ids": [kb["id"]],
            "strategies": ["multi_query"],
        },
        headers=no_model.headers,
    )
    # Multi-query calls a model; the requester does not hold model:invoke, so no delegation is issued.
    assert refused.status_code == 403
    assert refused.json()["code"] == "scope_not_held"
    deleted = await env.client.delete(f"{API}/runs/{run['id']}", headers=tenant.headers)
    assert deleted.status_code == 204
    assert (
        await env.client.get(f"{API}/runs/{run['id']}", headers=tenant.headers)
    ).status_code == 404
    assert await env.evaluate(run["id"]) == "skipped"
