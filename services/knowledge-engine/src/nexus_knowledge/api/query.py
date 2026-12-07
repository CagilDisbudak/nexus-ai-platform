"""Questions answered from knowledge bases, with citations (RAG-006, RAG-007).

The retrieval strategy is selectable (`classic` by default); the RAG Playground compares several at once.
"""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.answering import elapsed_ms
from nexus_knowledge.api.deps import QUERY, authorize, get_session, get_state
from nexus_knowledge.api.playground import (
    citations,
    load_knowledge_bases,
    retrieval_context,
    steps_out,
)
from nexus_knowledge.retrieval.base import RetrievalParams, StrategyUnavailableError
from nexus_knowledge.retrieval.strategies import answer_with_strategy, total_usage
from nexus_knowledge.schemas import (
    AnswerModel,
    AnswerUsage,
    QueryRequest,
    QueryResponse,
    RetrievalInfo,
)
from nexus_knowledge.vectors import TenantScope
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/knowledge", tags=["query"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("/query", response_model=QueryResponse)
async def query(request: Request, session: Session, body: QueryRequest) -> QueryResponse:
    started = time.perf_counter()
    auth = await authorize(request, QUERY, workspace_id=body.workspace_id)
    organization_id, workspace_id, _ = auth.workspace_scope()
    state = get_state(request)
    knowledge_bases = await load_knowledge_bases(
        session, organization_id, workspace_id, body.knowledge_base_ids
    )
    ctx = retrieval_context(
        request, state, session, TenantScope(organization_id, workspace_id), knowledge_bases
    )
    params = RetrievalParams(
        top_k=body.top_k,
        score_threshold=body.score_threshold,
        rerank=body.rerank,
        model=body.model,
        reasoning_effort=body.reasoning_effort,
    )
    try:
        result, answer = await answer_with_strategy(
            ctx, body.strategy, body.question, params, mode=body.mode, max_tokens=body.max_tokens
        )
    except StrategyUnavailableError as exc:
        raise ProblemError(409, exc.code, exc.detail) from exc
    retrieval = RetrievalInfo(
        top_k=body.top_k,
        score_threshold=body.score_threshold,
        knowledge_base_ids=[kb.id for kb in knowledge_bases],
        passages=len(result.passages),
        embedding_simulated=any(kb.embedding_backend == "deterministic" for kb in knowledge_bases),
        latency_ms=result.retrieval_latency_ms,
        strategy=body.strategy,
        rerank=body.rerank,
        steps=steps_out(result),
    )
    warnings: list[str] = []
    if retrieval.embedding_simulated:
        warnings.append(
            "Retrieval used the deterministic test embedder, which matches wording, not meaning."
        )
    warnings.extend(result.warnings)
    if not result.passages:
        detail = (
            "No knowledge base in this workspace has ready documents."
            if not knowledge_bases
            else "No passage in the selected knowledge bases is similar enough to the question."
        )
        warnings.append(detail)
    warnings.extend(answer.warnings)
    usage = total_usage(result)
    return QueryResponse(
        status=answer.status,  # type: ignore[arg-type]
        mode=answer.mode,  # type: ignore[arg-type]
        answer=answer.text,
        citations=citations(answer.passages, answer.cited) if answer.text else [],
        sources=citations(answer.passages),
        model=AnswerModel(**answer.model) if answer.model else None,
        usage=AnswerUsage(
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            cost_usd=str(usage.cost_usd),
            cost_basis=usage.cost_basis,
        )
        if usage.model_calls
        else None,
        warnings=warnings,
        retrieval=retrieval,
        latency_ms=elapsed_ms(started),
    )
