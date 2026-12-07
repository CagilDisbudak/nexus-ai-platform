"""Retrieval strategies behind one interface (RAG-006, ADR-0033).

| Key | What it does | Model calls |
|---|---|---|
| classic | Dense vector search (Qdrant) | none |
| rerank | Dense candidates, re-scored by a local cross-encoder | none |
| multi_query | Dense search for the question and model-written variants; best score per chunk | 1 |
| rag_fusion | The same queries, merged with Reciprocal Rank Fusion | 1 |
| hybrid | BM25 (Elasticsearch) and dense lists merged with Reciprocal Rank Fusion | none |
| self_rag | Self-RAG-inspired: relevance reflection, answer, support reflection (not the trained model) | 1 to 5 |
| corrective | Corrective RAG: a retrieval evaluator, then keep, combine, or re-retrieve with a rewritten query | 1 to 3 |
| graph | GraphRAG local search over the knowledge base's entity graph (Neo4j) | none |

Any strategy can additionally rerank its candidates (`RetrievalParams.rerank`). `answer_with_strategy` is the
entry point for the query API, the playground, and evaluations: it retrieves, composes the answer, and, for the
Self-RAG-inspired strategy, checks the answer's support.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

import anyio

from nexus_common.telemetry import tracer
from nexus_knowledge.answering import AnswerOutcome, Passage, compose_answer
from nexus_knowledge.metrics import RETRIEVAL_DURATION, RETRIEVAL_ERRORS
from nexus_knowledge.retrieval.base import (
    Ranked,
    RetrievalContext,
    RetrievalParams,
    Steps,
    StrategyRun,
    StrategyUnavailableError,
    Usage,
)
from nexus_knowledge.retrieval.fusion import max_merge, reciprocal_rank_fusion
from nexus_knowledge.retrieval.model_calls import (
    ModelOutputError,
    check_support,
    evaluate_retrieval,
    grade_relevance,
    query_variants,
    rewrite_query,
)
from nexus_knowledge.retrieval.search import dense_search, resolve

RRF_K = 60
STRICT_INSTRUCTIONS = (
    "A previous answer contained statements the sources do not support. Write only statements that the "
    "sources state directly, and cite each one."
)
NO_EXTERNAL_RETRIEVAL = "External web retrieval is not used: corrective retrieval stays within the selected knowledge bases."


@dataclass(frozen=True, slots=True)
class StrategyInfo:
    key: str
    label: str
    description: str
    uses_model: bool
    requires: str | None = None  # "lexical" or "graph"


STRATEGIES: dict[str, StrategyInfo] = {
    info.key: info
    for info in (
        StrategyInfo(
            "classic", "Classic", "Dense vector search over chunk embeddings (Qdrant).", False
        ),
        StrategyInfo(
            "rerank",
            "Reranking",
            "Dense candidates re-scored by a local cross-encoder model.",
            False,
        ),
        StrategyInfo(
            "multi_query",
            "Multi-query",
            "A model writes alternative queries; each passage keeps its best score across them.",
            True,
        ),
        StrategyInfo(
            "rag_fusion",
            "RAG-Fusion",
            "Alternative queries from a model, merged with Reciprocal Rank Fusion.",
            True,
        ),
        StrategyInfo(
            "hybrid",
            "Hybrid",
            "BM25 keyword search (Elasticsearch) and dense search merged with Reciprocal Rank Fusion.",
            False,
            "lexical",
        ),
        StrategyInfo(
            "self_rag",
            "Self-RAG-inspired",
            "A general model grades passage relevance and checks that the answer is supported. Inspired by "
            "Self-RAG; not the trained Self-RAG model.",
            True,
        ),
        StrategyInfo(
            "corrective",
            "Corrective RAG",
            "A retrieval evaluator grades passages; weak retrieval is corrected with a rewritten query. "
            "External web retrieval is not used.",
            True,
        ),
        StrategyInfo(
            "graph",
            "GraphRAG",
            "Local search over the knowledge base's entity graph (Neo4j): entities named in the question, "
            "their neighbors, and the passages that mention them.",
            False,
            "graph",
        ),
    )
}


def availability(ctx: RetrievalContext, key: str) -> str | None:
    """Why a strategy cannot run here, or None when it can."""
    info = STRATEGIES[key]
    if info.requires == "lexical" and ctx.lexical is None:
        return "Hybrid retrieval needs the Elasticsearch lexical index (enterprise profile)."
    if info.requires == "graph" and ctx.graph is None:
        return "GraphRAG needs the Neo4j graph index (enterprise profile)."
    if info.uses_model and (ctx.gateway is None or ctx.credential is None):
        return "This strategy calls a language model, and none is available here."
    return None


@dataclass(slots=True)
class _Run:
    steps: Steps
    usage: Usage
    warnings: list[str]


Details = dict[uuid.UUID, dict[str, float]]


def _pool(params: RetrievalParams) -> int:
    """Hits to fetch: enough to survive tenant re-checks, parent collapsing, and reranking."""
    return max(params.candidates, params.top_k * 2)


def renumber(passages: list[Passage]) -> list[Passage]:
    return [replace(passage, number=number) for number, passage in enumerate(passages, start=1)]


def _labeled(ranked: Ranked, label: str) -> Details:
    return {chunk_id: {label: score} for chunk_id, score in ranked}


async def _rerank(
    ctx: RetrievalContext, question: str, passages: list[Passage], run: _Run
) -> list[Passage]:
    if ctx.reranker is None:
        raise StrategyUnavailableError("reranker_unavailable", "No reranking model is configured.")
    if not passages:
        return passages
    started = time.perf_counter()
    reranker = ctx.reranker
    scores = await anyio.to_thread.run_sync(
        reranker.score, question, [passage.chunk.text for passage in passages]
    )
    order = sorted(
        enumerate(zip(passages, scores, strict=True)), key=lambda pair: (-pair[1][1], pair[0])
    )
    run.steps.record(
        "rerank",
        started,
        model=reranker.model,
        simulated=reranker.simulated,
        candidates=len(passages),
    )
    if reranker.simulated:
        run.warnings.append(
            "Reranking used the deterministic test reranker, which matches wording, not meaning."
        )
    return [
        replace(passage, score=float(score), scores={**passage.scores, "rerank": float(score)})
        for _, (passage, score) in order
    ]


async def _finish(
    ctx: RetrievalContext,
    question: str,
    params: RetrievalParams,
    run: _Run,
    ranked: Ranked,
    details: Details,
    *,
    force_rerank: bool = False,
) -> list[Passage]:
    """Resolve ranked chunks to passages, rerank when asked, and keep the best `top_k`."""
    rerank = params.rerank or force_rerank
    limit = min(_pool(params), ctx.settings.max_rerank_candidates) if rerank else params.top_k
    passages = await resolve(ctx, ranked, limit, details=details)
    if rerank:
        passages = await _rerank(ctx, question, passages, run)
    return renumber(passages[: params.top_k])


async def _dense(
    ctx: RetrievalContext,
    params: RetrievalParams,
    run: _Run,
    query: str,
    label: str = "dense_search",
) -> Ranked:
    started = time.perf_counter()
    ranked = await dense_search(ctx, query, limit=_pool(params), threshold=params.score_threshold)
    run.steps.record(label, started, query=query, hits=len(ranked))
    return ranked


async def _classic(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    ranked = await _dense(ctx, params, run, question)
    return await _finish(ctx, question, params, run, ranked, _labeled(ranked, "dense"))


async def _reranked(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    ranked = await _dense(ctx, params, run, question)
    return await _finish(
        ctx, question, params, run, ranked, _labeled(ranked, "dense"), force_rerank=True
    )


async def _queries(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[str]:
    started = time.perf_counter()
    try:
        variants = await query_variants(ctx, params, run.usage, question)
    except ModelOutputError as exc:
        run.steps.record("generate_queries", started, error=str(exc))
        run.warnings.append(
            f"The model's query variants were unusable ({exc}); only the question was searched."
        )
        return [question]
    run.steps.record("generate_queries", started, queries=variants)
    return [question, *variants]


async def _multi_query(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    queries = await _queries(ctx, question, params, run)
    lists = [await _dense(ctx, params, run, query) for query in queries]
    started = time.perf_counter()
    merged = max_merge(lists)
    run.steps.record("merge", started, method="max_score", lists=len(lists), chunks=len(merged))
    return await _finish(ctx, question, params, run, merged, _labeled(merged, "dense"))


async def _rag_fusion(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    queries = await _queries(ctx, question, params, run)
    lists = [await _dense(ctx, params, run, query) for query in queries]
    started = time.perf_counter()
    fused = reciprocal_rank_fusion(lists, k=RRF_K)
    run.steps.record(
        "fuse",
        started,
        method="reciprocal_rank_fusion",
        k=RRF_K,
        lists=len(lists),
        chunks=len(fused),
    )
    return await _finish(ctx, question, params, run, fused, _labeled(fused, "rrf"))


async def _hybrid(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    if ctx.lexical is None:
        raise StrategyUnavailableError(
            "lexical_index_unavailable",
            "Hybrid retrieval needs the Elasticsearch lexical index (enterprise profile).",
        )
    dense = await _dense(ctx, params, run, question)
    started = time.perf_counter()
    lexical = await ctx.lexical.search(
        ctx.scope, [kb.id for kb in ctx.knowledge_bases], question, _pool(params)
    )
    run.steps.record("lexical_search", started, query=question, hits=len(lexical), scoring="BM25")
    started = time.perf_counter()
    fused = reciprocal_rank_fusion([dense, lexical], k=RRF_K)
    run.steps.record(
        "fuse", started, method="reciprocal_rank_fusion", k=RRF_K, lists=2, chunks=len(fused)
    )
    dense_scores, bm25 = dict(dense), dict(lexical)
    details: Details = {}
    for chunk_id, score in fused:
        detail = {"rrf": score}
        if chunk_id in dense_scores:
            detail["dense"] = dense_scores[chunk_id]
        if chunk_id in bm25:
            detail["bm25"] = bm25[chunk_id]
        details[chunk_id] = detail
    return await _finish(ctx, question, params, run, fused, details)


async def _graph(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    if ctx.graph is None:
        raise StrategyUnavailableError(
            "graph_index_unavailable", "GraphRAG needs the Neo4j graph index (enterprise profile)."
        )
    started = time.perf_counter()
    result = await ctx.graph.search(
        ctx.scope, [kb.id for kb in ctx.knowledge_bases], question, _pool(params)
    )
    run.steps.record(
        "graph_search",
        started,
        matched_entities=result.matched_entities,
        related_entities=result.related_entities,
        hits=len(result.ranked),
    )
    if not result.matched_entities:
        run.warnings.append("No entity named in the question was found in the knowledge graph.")
    return await _finish(
        ctx, question, params, run, result.ranked, _labeled(result.ranked, "graph")
    )


async def _graded(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run, query: str
) -> tuple[list[Passage], list[Passage]]:
    """Retrieve for `query` and grade each passage's relevance to `question`: (relevant, all graded)."""
    label = "dense_search" if query == question else "dense_search_rewritten"
    ranked = await _dense(ctx, params, run, query, label)
    passages = await _finish(ctx, question, params, run, ranked, _labeled(ranked, "dense"))
    if not passages:
        return [], []
    started = time.perf_counter()
    try:
        grades = await grade_relevance(ctx, params, run.usage, question, passages)
    except ModelOutputError as exc:
        run.steps.record("grade_relevance", started, error=str(exc))
        run.warnings.append(f"Relevance grades were unusable ({exc}); every passage was kept.")
        return passages, passages
    run.steps.record(
        "grade_relevance",
        started,
        relevant=[number for number, relevant in grades.items() if relevant],
        not_relevant=[number for number, relevant in grades.items() if not relevant],
    )
    return [passage for passage in passages if grades[passage.number]], passages


async def _self_rag(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    relevant, graded = await _graded(ctx, question, params, run, question)
    if graded and not relevant:
        started = time.perf_counter()
        try:
            query = await rewrite_query(ctx, params, run.usage, question)
        except ModelOutputError as exc:
            run.steps.record("rewrite_query", started, error=str(exc))
            run.warnings.append(f"The rewritten query was unusable ({exc}).")
            return []
        run.steps.record("rewrite_query", started, query=query)
        relevant, _ = await _graded(ctx, question, params, run, query)
    if not relevant:
        run.warnings.append("No retrieved passage was graded relevant to the question.")
    return renumber(relevant)


async def _corrective(
    ctx: RetrievalContext, question: str, params: RetrievalParams, run: _Run
) -> list[Passage]:
    ranked = await _dense(ctx, params, run, question)
    passages = await _finish(ctx, question, params, run, ranked, _labeled(ranked, "dense"))
    if not passages:
        return []
    started = time.perf_counter()
    try:
        grades = await evaluate_retrieval(ctx, params, run.usage, question, passages)
    except ModelOutputError as exc:
        run.steps.record("evaluate_retrieval", started, error=str(exc))
        run.warnings.append(
            f"The retrieval evaluator's reply was unusable ({exc}); the passages were kept."
        )
        return passages
    correct = [passage for passage in passages if grades[passage.number] == "correct"]
    ambiguous = [passage for passage in passages if grades[passage.number] == "ambiguous"]
    action = "correct" if correct else "ambiguous" if ambiguous else "incorrect"
    run.steps.record(
        "evaluate_retrieval",
        started,
        grades=[{"passage": number, "grade": grade} for number, grade in sorted(grades.items())],
        action=action,
    )
    if action == "correct":
        return renumber(correct)
    started = time.perf_counter()
    try:
        query = await rewrite_query(ctx, params, run.usage, question)
    except ModelOutputError as exc:
        run.steps.record("rewrite_query", started, error=str(exc))
        run.warnings.append(f"The rewritten query was unusable ({exc}).")
        return renumber(ambiguous)
    run.steps.record("rewrite_query", started, query=query, external_retrieval="disabled")
    run.warnings.append(NO_EXTERNAL_RETRIEVAL)
    retry = await _dense(ctx, params, run, query, "dense_search_rewritten")
    extra = await _finish(ctx, question, params, run, retry, _labeled(retry, "dense"))
    seen = {passage.chunk.id for passage in ambiguous}
    combined = renumber(ambiguous + [p for p in extra if p.chunk.id not in seen])
    if action == "ambiguous" or not combined:
        return combined[: params.top_k]
    # Nothing was even partly relevant: grade the corrected retrieval before using it.
    started = time.perf_counter()
    try:
        regrade = await evaluate_retrieval(ctx, params, run.usage, question, combined)
    except ModelOutputError as exc:
        run.steps.record("evaluate_retrieval", started, error=str(exc))
        run.warnings.append(f"The retrieval evaluator's reply was unusable ({exc}).")
        return []
    kept = [passage for passage in combined if regrade[passage.number] != "incorrect"]
    run.steps.record(
        "evaluate_retrieval",
        started,
        grades=[{"passage": number, "grade": grade} for number, grade in sorted(regrade.items())],
        kept=len(kept),
    )
    return renumber(kept[: params.top_k])


Implementation = Callable[[RetrievalContext, str, RetrievalParams, _Run], Awaitable[list[Passage]]]
_IMPLEMENTATIONS: dict[str, Implementation] = {
    "classic": _classic,
    "rerank": _reranked,
    "multi_query": _multi_query,
    "rag_fusion": _rag_fusion,
    "hybrid": _hybrid,
    "self_rag": _self_rag,
    "corrective": _corrective,
    "graph": _graph,
}


async def run_strategy(
    ctx: RetrievalContext, key: str, question: str, params: RetrievalParams
) -> StrategyRun:
    """Retrieve passages with one strategy. Raises `StrategyUnavailableError` when it cannot run here."""
    if key not in STRATEGIES:
        raise StrategyUnavailableError("unknown_strategy", f"Unknown retrieval strategy {key!r}.")
    reason = availability(ctx, key)
    if reason is not None:
        raise StrategyUnavailableError("strategy_unavailable", reason)
    started = time.perf_counter()
    run = _Run(Steps(), Usage(), [])
    with tracer("nexus.knowledge").start_as_current_span(
        f"retrieve {key}",
        attributes={"nexus.retrieval.strategy": key, "nexus.retrieval.top_k": params.top_k},
    ) as span:
        try:
            passages = await _IMPLEMENTATIONS[key](ctx, question, params, run)
        except Exception:
            RETRIEVAL_ERRORS.labels(key).inc()
            raise
        span.set_attribute("nexus.retrieval.passages", len(passages))
    RETRIEVAL_DURATION.labels(key).observe(time.perf_counter() - started)
    return StrategyRun(
        strategy=key,
        passages=passages,
        steps=run.steps,
        usage=run.usage,
        warnings=run.warnings,
        retrieval_latency_ms=int((time.perf_counter() - started) * 1000),
    )


async def answer_with_strategy(
    ctx: RetrievalContext,
    key: str,
    question: str,
    params: RetrievalParams,
    *,
    mode: str,
    max_tokens: int,
) -> tuple[StrategyRun, AnswerOutcome]:
    """Retrieve with `key` and compose the answer (also kept in `StrategyRun.answer`)."""
    result = await run_strategy(ctx, key, question, params)
    outcome = await compose_answer(
        ctx.gateway,
        ctx.credential,
        ctx.scope.workspace_id,
        question,
        result.passages,
        mode=mode,
        model=params.model,
        max_tokens=max_tokens,
        reasoning_effort=params.reasoning_effort,
    )
    if key == "self_rag" and mode == "generative":
        outcome = await _check_support(ctx, question, params, result, outcome, max_tokens)
    result.answer = outcome
    return result, outcome


async def _check_support(
    ctx: RetrievalContext,
    question: str,
    params: RetrievalParams,
    result: StrategyRun,
    outcome: AnswerOutcome,
    max_tokens: int,
) -> AnswerOutcome:
    """Self-RAG's support reflection: an unsupported answer is regenerated once, then withheld."""
    for attempt in (1, 2):
        if outcome.status != "answered" or not outcome.text:
            return outcome
        started = time.perf_counter()
        try:
            support, unsupported = await check_support(
                ctx, params, result.usage, question, outcome.text, outcome.passages
            )
        except ModelOutputError as exc:
            result.steps.record("check_support", started, attempt=attempt, error=str(exc))
            outcome.warnings.append(f"The support check's reply was unusable ({exc}).")
            return outcome
        result.steps.record(
            "check_support", started, attempt=attempt, support=support, unsupported=unsupported
        )
        if support == "partially":
            outcome.warnings.append(
                "The support check found statements the sources do not fully support: "
                + "; ".join(unsupported or ["(not itemized)"])
            )
        if support != "none":
            return outcome
        if attempt == 1:
            # The rejected answer's cost stays in the strategy's usage.
            result.usage.merge(outcome.usage)
            outcome = await compose_answer(
                ctx.gateway,
                ctx.credential,
                ctx.scope.workspace_id,
                question,
                outcome.passages,
                mode="generative",
                model=params.model,
                max_tokens=max_tokens,
                reasoning_effort=params.reasoning_effort,
                instructions=STRICT_INSTRUCTIONS,
            )
    return AnswerOutcome(
        "insufficient_evidence",
        "generative",
        None,
        [],
        outcome.passages,
        outcome.model,
        outcome.usage,
        [*outcome.warnings, "The answer failed the support check twice, so it is withheld."],
    )


def total_usage(result: StrategyRun) -> Usage:
    """Retrieval and answer usage together."""
    usage = Usage()
    usage.merge(result.usage)
    if result.answer is not None:
        usage.merge(result.answer.usage)
    return usage
