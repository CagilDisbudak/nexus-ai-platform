"""Questions answered from knowledge bases, with citations (RAG-006 classic, RAG-007)."""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.answering import (
    Passage,
    build_messages,
    elapsed_ms,
    extractive_answer,
    parse_answer,
    retrieve,
)
from nexus_knowledge.api.deps import QUERY, authorize, credential_headers, get_session, get_state
from nexus_knowledge.models import KnowledgeBase
from nexus_knowledge.schemas import (
    AnswerModel,
    AnswerUsage,
    Citation,
    QueryRequest,
    QueryResponse,
    RetrievalInfo,
)
from nexus_knowledge.vectors import TenantScope
from nexus_service.errors import not_found

router = APIRouter(prefix="/api/v1/knowledge", tags=["query"])
Session = Annotated[AsyncSession, Depends(get_session)]


def _citations(passages: list[Passage], numbers: list[int] | None = None) -> list[Citation]:
    by_number = {passage.number: passage for passage in passages}
    selected = [by_number[n] for n in numbers] if numbers is not None else passages
    return [Citation(**passage.as_citation()) for passage in selected]


@router.post("/query", response_model=QueryResponse)
async def query(request: Request, session: Session, body: QueryRequest) -> QueryResponse:
    started = time.perf_counter()
    auth = await authorize(request, QUERY, workspace_id=body.workspace_id)
    organization_id, workspace_id, _ = auth.workspace_scope()
    state = get_state(request)

    statement = select(KnowledgeBase).where(
        KnowledgeBase.organization_id == organization_id,
        KnowledgeBase.workspace_id == workspace_id,
        KnowledgeBase.deleted_at.is_(None),
    )
    if body.knowledge_base_ids is not None:
        statement = statement.where(KnowledgeBase.id.in_(body.knowledge_base_ids))
    knowledge_bases = list((await session.execute(statement)).scalars())
    if body.knowledge_base_ids is not None and len(knowledge_bases) != len(
        set(body.knowledge_base_ids)
    ):
        raise not_found("One or more knowledge bases were not found in this workspace.")

    passages = await retrieve(
        session,
        state.settings,
        state.index,
        TenantScope(organization_id, workspace_id),
        knowledge_bases,
        body.question,
        top_k=body.top_k,
        score_threshold=body.score_threshold,
    )
    retrieval = RetrievalInfo(
        top_k=body.top_k,
        score_threshold=body.score_threshold,
        knowledge_base_ids=[kb.id for kb in knowledge_bases],
        passages=len(passages),
        embedding_simulated=any(kb.embedding_backend == "deterministic" for kb in knowledge_bases),
        latency_ms=elapsed_ms(started),
    )
    warnings: list[str] = []
    if retrieval.embedding_simulated:
        warnings.append(
            "Retrieval used the deterministic test embedder, which matches wording, not meaning."
        )
    if not passages:
        detail = (
            "No knowledge base in this workspace has ready documents."
            if not knowledge_bases
            else "No passage in the selected knowledge bases is similar enough to the question."
        )
        return QueryResponse(
            status="insufficient_evidence",
            mode=body.mode,
            answer=None,
            citations=[],
            sources=[],
            model=None,
            usage=None,
            warnings=[*warnings, detail],
            retrieval=retrieval,
            latency_ms=elapsed_ms(started),
        )

    if body.mode == "extractive":
        text, numbers = extractive_answer(passages)
        return QueryResponse(
            status="answered",
            mode="extractive",
            answer=text,
            citations=_citations(passages, numbers),
            sources=_citations(passages),
            model=None,
            usage=None,
            warnings=[
                *warnings,
                "Extractive answer: the most relevant passages, quoted; no language model was used.",
            ],
            retrieval=retrieval,
            latency_ms=elapsed_ms(started),
        )

    payload: dict[str, Any] = {
        "workspace_id": str(workspace_id),
        "messages": build_messages(body.question, passages),
        "max_tokens": body.max_tokens,
        "temperature": 0.1,
    }
    if body.model:
        payload["model"] = body.model
    if body.reasoning_effort:
        payload["reasoning_effort"] = body.reasoning_effort
    completion = await state.gateway.complete(credential_headers(request), payload)
    nexus = completion.get("nexus", {})
    usage = completion.get("usage", {})
    content = ((completion.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    parsed = parse_answer(content, len(passages))
    model = AnswerModel(
        alias=str(nexus.get("model_alias", completion.get("model", ""))),
        provider_kind=str(nexus.get("provider_kind", "")),
        simulated=bool(nexus.get("simulated", False)),
    )
    cost = nexus.get("cost") or {}
    answer_usage = AnswerUsage(
        prompt_tokens=int(usage.get("prompt_tokens", 0)),
        completion_tokens=int(usage.get("completion_tokens", 0)),
        cost_usd=str(cost.get("amount_usd", "0")),
        cost_basis=str(cost.get("basis", "none")),
    )
    warnings.extend(str(w) for w in nexus.get("warnings") or [])
    if model.simulated:
        warnings.append("The answer comes from the simulated provider: no AI inference happened.")
    if parsed.insufficient:
        return QueryResponse(
            status="insufficient_evidence",
            mode="generative",
            answer=None,
            citations=[],
            sources=_citations(passages),
            model=model,
            usage=answer_usage,
            warnings=[
                *warnings,
                "The model found no answer to the question in the retrieved passages.",
            ],
            retrieval=retrieval,
            latency_ms=elapsed_ms(started),
        )
    if parsed.removed:
        warnings.append(
            "Removed citation markers that matched no source: "
            + ", ".join(f"[{n}]" for n in parsed.removed)
            + "."
        )
    if not parsed.cited:
        warnings.append(
            "The model did not cite any source; check the answer against the sources below."
        )
    return QueryResponse(
        status="answered",
        mode="generative",
        answer=parsed.text,
        citations=_citations(passages, parsed.cited),
        sources=_citations(passages),
        model=model,
        usage=answer_usage,
        warnings=warnings,
        retrieval=retrieval,
        latency_ms=elapsed_ms(started),
    )
