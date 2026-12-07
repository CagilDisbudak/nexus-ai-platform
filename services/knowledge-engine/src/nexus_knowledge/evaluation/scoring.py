"""Scores of one result and per-strategy summaries, computed from stored records (EVAL-003, ADR-0035).

`deterministic_metrics` applies the definitions of `evaluation.metrics` to a result's ranked passages (by
document ID), its citations, and its labels. `summarize` aggregates stored results per strategy: means over the
defined values only (with their count), nearest-rank latency percentiles over successful results, and the
model usage of the strategies and, separately, of the judge. Exports and `scripts/rag_eval.py verify` use the
same definitions, so every number can be recomputed from an export.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from nexus_knowledge.evaluation import metrics

DETERMINISTIC_METRICS = (
    "precision_at_k",
    "recall_at_k",
    "mrr",
    "ndcg_at_k",
    "evidence_recall",
    "citation_correctness",
)
JUDGE_METRICS = ("answer_relevance", "faithfulness", "context_relevance")

METRIC_DEFINITIONS: list[dict[str, str]] = [
    {
        "key": "precision_at_k",
        "label": "Precision@K",
        "kind": "deterministic",
        "definition": "|relevant ∩ D_K| / K, where D_K is the order in which documents first appear among "
        "the top-K passages; unfilled positions count as non-relevant. Null without relevant documents.",
    },
    {
        "key": "recall_at_k",
        "label": "Recall@K",
        "kind": "deterministic",
        "definition": "|relevant ∩ D_K| / |relevant|. Null without relevant documents.",
    },
    {
        "key": "mrr",
        "label": "MRR",
        "kind": "deterministic",
        "definition": "1 / position of the first relevant document in D_K, 0 when none is retrieved; the "
        "summary mean over items is the mean reciprocal rank. Null without relevant documents.",
    },
    {
        "key": "ndcg_at_k",
        "label": "NDCG@K",
        "kind": "deterministic",
        "definition": "DCG / IDCG with binary gains: DCG = Σ rel_i / log2(i + 1) over D_K, IDCG = "
        "Σ_{i=1}^{min(K, |relevant|)} 1 / log2(i + 1). Null without relevant documents.",
    },
    {
        "key": "evidence_recall",
        "label": "Evidence recall",
        "kind": "deterministic",
        "definition": "Share of expected evidence strings found in the text of the top-K passages after "
        "case folding and whitespace normalization. Null without expected evidence.",
    },
    {
        "key": "citation_correctness",
        "label": "Citation correctness",
        "kind": "deterministic",
        "definition": "Share of the answer's citations whose passage comes from a relevant document or "
        "contains expected evidence. Null without citations or without both labels.",
    },
    {
        "key": "answer_relevance",
        "label": "Answer relevance",
        "kind": "llm_as_a_judge",
        "definition": "The judge model rates how well the answer addresses the question from 1 to 5; stored "
        "as (score - 1) / 4. Null without an answer or with an unusable judge reply.",
    },
    {
        "key": "faithfulness",
        "label": "Faithfulness",
        "kind": "llm_as_a_judge",
        "definition": "The judge model lists the answer's claims and marks each as supported by the cited "
        "passages or not; supported claims / total claims. Null without an answer or claims.",
    },
    {
        "key": "context_relevance",
        "label": "Context relevance",
        "kind": "llm_as_a_judge",
        "definition": "The judge model names the retrieved passages that contain information needed to "
        "answer the question; relevant retrieved passages / retrieved passages. Null without passages.",
    },
    {
        "key": "latency_ms",
        "label": "Latency",
        "kind": "operational",
        "definition": "Wall-clock milliseconds of retrieval and answer composition (the judge excluded); "
        "the summary reports nearest-rank p50 and p95 over successful results.",
    },
    {
        "key": "tokens_and_cost",
        "label": "Tokens and cost",
        "kind": "operational",
        "definition": "Prompt and completion tokens and cost in USD reported by the LLM gateway for the "
        "strategy's model calls and its answer; the judge's usage is reported separately.",
    },
]


def deterministic_metrics(
    *,
    passage_documents: Sequence[str],
    passage_texts: Sequence[str],
    cited: Sequence[metrics.CitedPassage],
    relevant: set[str],
    evidence: Sequence[str],
    k: int,
) -> dict[str, Any]:
    """Every deterministic metric of one result (None where undefined)."""
    ranking = metrics.document_ranking(passage_documents, k)
    return {
        "k": k,
        "precision_at_k": metrics.precision_at_k(ranking, relevant, k),
        "recall_at_k": metrics.recall_at_k(ranking, relevant, k),
        "mrr": metrics.reciprocal_rank(ranking, relevant),
        "ndcg_at_k": metrics.ndcg_at_k(ranking, relevant, k),
        "evidence_recall": metrics.evidence_recall(passage_texts[:k], evidence),
        "citation_correctness": metrics.citation_correctness(cited, relevant, evidence),
    }


def metrics_from_record(
    ranked: Sequence[Mapping[str, Any]],
    citations: Sequence[Mapping[str, Any]],
    expected: Mapping[str, Any],
    k: int,
) -> dict[str, Any]:
    """Recompute a stored (or exported) result's deterministic metrics from its ranked passages."""
    text_by_rank = {int(passage["rank"]): str(passage["text"]) for passage in ranked}
    cited = [
        metrics.CitedPassage(str(c["document_id"]), text_by_rank.get(int(c["number"]), ""))
        for c in citations
    ]
    return deterministic_metrics(
        passage_documents=[str(passage["document_id"]) for passage in ranked],
        passage_texts=[str(passage["text"]) for passage in ranked],
        cited=cited,
        relevant=set(expected.get("relevant_keys") or []),
        evidence=list(expected.get("expected_evidence") or []),
        k=k,
    )


@dataclass(frozen=True, slots=True)
class ResultFacts:
    """The stored fields of one result that the summary uses."""

    strategy: str
    status: str
    error_code: str | None
    answer_status: str | None
    metrics: Mapping[str, Any]
    judge: Mapping[str, Any] | None
    latency_ms: int
    retrieval_latency_ms: int
    model_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal


def _stat(values: Iterable[float | None]) -> dict[str, Any]:
    collected = list(values)
    return {
        "mean": metrics.mean(collected),
        "defined": sum(1 for value in collected if value is not None),
    }


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.00000001")))


def _judge_summary(rows: list[ResultFacts]) -> dict[str, Any] | None:
    judged = [row.judge for row in rows if row.judge is not None]
    if not judged:
        return None
    models = sorted({str(j.get("model") or j.get("requested_model") or "") for j in judged} - {""})
    return {
        "method": "llm_as_a_judge",
        "models": models,
        "simulated": any(bool(j.get("simulated")) for j in judged),
        "judged": len(judged),
        "unusable": sum(
            1
            for j in judged
            if j.get("error") is not None
            or all((j.get("metrics") or {}).get(key) is None for key in JUDGE_METRICS)
        ),
        "metrics": {
            key: _stat((j.get("metrics") or {}).get(key) for j in judged) for key in JUDGE_METRICS
        },
        "model_calls": sum(int(j.get("model_calls") or 0) for j in judged),
        "prompt_tokens": sum(int(j.get("prompt_tokens") or 0) for j in judged),
        "completion_tokens": sum(int(j.get("completion_tokens") or 0) for j in judged),
        "cost_usd": _money(
            sum((Decimal(str(j.get("cost_usd") or "0")) for j in judged), Decimal(0))
        ),
    }


def summarize(
    strategies: Sequence[str], labels: Mapping[str, str], results: Iterable[ResultFacts]
) -> dict[str, Any]:
    """Per-strategy aggregates in the run's strategy order."""
    by_strategy: dict[str, list[ResultFacts]] = {strategy: [] for strategy in strategies}
    for result in results:
        by_strategy.setdefault(result.strategy, []).append(result)
    out: list[dict[str, Any]] = []
    for strategy, rows in by_strategy.items():
        ok = [row for row in rows if row.status == "ok"]
        latencies = [float(row.latency_ms) for row in ok]
        retrieval = [float(row.retrieval_latency_ms) for row in ok]
        prompt = sum(row.prompt_tokens for row in rows)
        completion = sum(row.completion_tokens for row in rows)
        out.append(
            {
                "strategy": strategy,
                "label": labels.get(strategy, strategy),
                "results": len(rows),
                "ok": len(ok),
                "errors": len(rows) - len(ok),
                "error_codes": dict(
                    sorted(
                        Counter(
                            row.error_code or "error" for row in rows if row.status != "ok"
                        ).items()
                    )
                ),
                "answers": dict(
                    sorted(Counter(row.answer_status for row in ok if row.answer_status).items())
                ),
                "metrics": {
                    key: _stat(row.metrics.get(key) for row in ok) for key in DETERMINISTIC_METRICS
                },
                "judge": _judge_summary(ok),
                "latency_ms": {
                    "p50": metrics.percentile(latencies, 0.5),
                    "p95": metrics.percentile(latencies, 0.95),
                },
                "retrieval_latency_ms": {
                    "p50": metrics.percentile(retrieval, 0.5),
                    "p95": metrics.percentile(retrieval, 0.95),
                },
                "model_calls": sum(row.model_calls for row in rows),
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": prompt + completion,
                "cost_usd": _money(sum((row.cost_usd for row in rows), Decimal(0))),
            }
        )
    return {"strategies": out}
