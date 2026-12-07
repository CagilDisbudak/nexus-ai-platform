"""RAG Playground (EVAL-001): run several retrieval strategies on one question and compare them side by side.

Strategies run one after another, so their latencies are measured without competing for the embedder. A
strategy that cannot run here (missing index or model) or fails is reported in its own column; the others still
run. Model calls use the caller's own credential, so model permissions, data classification, and budgets apply.
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.answering import Passage, elapsed_ms
from nexus_knowledge.api.deps import QUERY, authorize, credential_headers, get_session, get_state
from nexus_knowledge.models import KnowledgeBase
from nexus_knowledge.retrieval.base import (
    RetrievalContext,
    RetrievalParams,
    StrategyRun,
    StrategyUnavailableError,
    Usage,
)
from nexus_knowledge.retrieval.rerank import get_reranker
from nexus_knowledge.retrieval.strategies import (
    STRATEGIES,
    answer_with_strategy,
    availability,
    total_usage,
)
from nexus_knowledge.schemas import (
    AnswerModel,
    Citation,
    PlaygroundRequest,
    PlaygroundResponse,
    PlaygroundResult,
    ProblemOut,
    StrategyInfoOut,
    StrategyStep,
    StrategyUsage,
)
from nexus_knowledge.state import KnowledgeState
from nexus_knowledge.vectors import TenantScope
from nexus_service.errors import ProblemError, not_found

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["retrieval"])
Session = Annotated[AsyncSession, Depends(get_session)]


async def load_knowledge_bases(
    session: AsyncSession,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    knowledge_base_ids: list[uuid.UUID] | None,
) -> list[KnowledgeBase]:
    """The selected knowledge bases of the workspace (all when none are named); 404 if one is missing."""
    statement = select(KnowledgeBase).where(
        KnowledgeBase.organization_id == organization_id,
        KnowledgeBase.workspace_id == workspace_id,
        KnowledgeBase.deleted_at.is_(None),
    )
    if knowledge_base_ids is not None:
        statement = statement.where(KnowledgeBase.id.in_(knowledge_base_ids))
    knowledge_bases = list((await session.execute(statement.order_by(KnowledgeBase.id))).scalars())
    if knowledge_base_ids is not None and len(knowledge_bases) != len(set(knowledge_base_ids)):
        raise not_found("One or more knowledge bases were not found in this workspace.")
    return knowledge_bases


def retrieval_context(
    request: Request,
    state: KnowledgeState,
    session: AsyncSession,
    scope: TenantScope,
    knowledge_bases: list[KnowledgeBase],
) -> RetrievalContext:
    return RetrievalContext(
        session=session,
        settings=state.settings,
        index=state.index,
        scope=scope,
        knowledge_bases=knowledge_bases,
        gateway=state.gateway,
        credential=credential_headers(request),
        lexical=state.lexical,
        graph=state.graph,
        reranker=get_reranker(state.settings),
    )


def citations(passages: list[Passage], numbers: list[int] | None = None) -> list[Citation]:
    by_number = {passage.number: passage for passage in passages}
    selected = (
        [by_number[n] for n in numbers if n in by_number] if numbers is not None else passages
    )
    return [Citation(**passage.as_citation()) for passage in selected]


def usage_out(usage: Usage) -> StrategyUsage:
    return StrategyUsage(
        model_calls=usage.model_calls,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=str(usage.cost_usd),
        cost_basis=usage.cost_basis,
        simulated=usage.simulated,
        models=list(usage.models),
    )


def steps_out(result: StrategyRun) -> list[StrategyStep]:
    return [
        StrategyStep(name=s.name, detail=s.detail, latency_ms=s.latency_ms) for s in result.steps
    ]


def _failed(key: str, status: str, code: str, detail: str, started: float) -> PlaygroundResult:
    empty = usage_out(Usage())
    return PlaygroundResult(
        strategy=key,  # type: ignore[arg-type]
        label=STRATEGIES[key].label,
        status=status,  # type: ignore[arg-type]
        answer=None,
        citations=[],
        sources=[],
        steps=[],
        model=None,
        retrieval_usage=empty,
        answer_usage=empty,
        usage=empty,
        retrieval_latency_ms=0,
        latency_ms=elapsed_ms(started),
        warnings=[],
        error=ProblemOut(code=code, detail=detail),
    )


async def _compare_one(
    ctx: RetrievalContext, key: str, body: PlaygroundRequest, params: RetrievalParams
) -> PlaygroundResult:
    started = time.perf_counter()
    try:
        result, answer = await answer_with_strategy(
            ctx, key, body.question, params, mode=body.mode, max_tokens=body.max_tokens
        )
    except StrategyUnavailableError as exc:
        return _failed(key, "unavailable", exc.code, exc.detail, started)
    except ProblemError as exc:
        return _failed(key, "error", exc.code, exc.detail, started)
    except Exception:  # one failing strategy must not hide the others' results
        logger.exception("playground_strategy_failed", strategy=key)
        return _failed(
            key, "error", "strategy_failed", "The strategy failed unexpectedly.", started
        )
    model = AnswerModel(**answer.model) if answer.model else None
    return PlaygroundResult(
        strategy=key,  # type: ignore[arg-type]
        label=STRATEGIES[key].label,
        status=answer.status,  # type: ignore[arg-type]
        answer=answer.text,
        citations=citations(answer.passages, answer.cited) if answer.text else [],
        sources=citations(result.passages),
        steps=steps_out(result),
        model=model,
        retrieval_usage=usage_out(result.usage),
        answer_usage=usage_out(answer.usage),
        usage=usage_out(total_usage(result)),
        retrieval_latency_ms=result.retrieval_latency_ms,
        latency_ms=elapsed_ms(started),
        warnings=[*result.warnings, *answer.warnings],
        error=None,
    )


@router.get("/strategies", response_model=list[StrategyInfoOut])
async def list_strategies(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[StrategyInfoOut]:
    """Retrieval strategies and whether each can run in this deployment for the caller."""
    auth = await authorize(request, QUERY, workspace_id=workspace_id, feature="rag_playground")
    organization_id, workspace, _ = auth.workspace_scope()
    ctx = retrieval_context(
        request, get_state(request), session, TenantScope(organization_id, workspace), []
    )
    out: list[StrategyInfoOut] = []
    for info in STRATEGIES.values():
        reason = availability(ctx, info.key)
        out.append(
            StrategyInfoOut(
                key=info.key,  # type: ignore[arg-type]
                label=info.label,
                description=info.description,
                uses_model=info.uses_model,
                requires=info.requires,  # type: ignore[arg-type]
                available=reason is None,
                unavailable_reason=reason,
            )
        )
    return out


@router.post("/playground", response_model=PlaygroundResponse)
async def compare(
    request: Request, session: Session, body: PlaygroundRequest
) -> PlaygroundResponse:
    """Run the selected strategies on one question; each result has passages, answer, citations, cost."""
    started = time.perf_counter()
    auth = await authorize(request, QUERY, workspace_id=body.workspace_id, feature="rag_playground")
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
        candidates=body.candidates,
        query_variants=body.query_variants,
        model=body.model,
        reasoning_effort=body.reasoning_effort,
    )
    results = [await _compare_one(ctx, key, body, params) for key in dict.fromkeys(body.strategies)]
    return PlaygroundResponse(
        question=body.question,
        mode=body.mode,
        top_k=body.top_k,
        rerank=body.rerank,
        knowledge_base_ids=[kb.id for kb in knowledge_bases],
        embedding_simulated=any(kb.embedding_backend == "deterministic" for kb in knowledge_bases),
        results=results,
        latency_ms=elapsed_ms(started),
    )
