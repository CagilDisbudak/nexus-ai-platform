"""Retrieval strategy contract (RAG-006, ADR-0033).

Every strategy takes a question and a `RetrievalContext` and returns a `StrategyRun`: the passages it selected
(best first, numbered from 1), the intermediate steps it took (generated queries, grades, fused lists), the model
usage it caused, and warnings. Answers are composed afterwards (`answering.compose_answer`); the Self-RAG-inspired
strategy also critiques its own answer.

All searches carry the caller's organization and workspace (RAG-008), and every hit is re-checked in PostgreSQL
before it becomes a passage (`retrieval.search.resolve`).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from nexus_knowledge.answering import AnswerOutcome, GatewayClient, Passage
    from nexus_knowledge.config import Settings
    from nexus_knowledge.models import KnowledgeBase
    from nexus_knowledge.vectors import TenantScope, VectorIndex

# Chunk IDs with scores, best first.
Ranked = list[tuple[uuid.UUID, float]]


class StrategyUnavailableError(Exception):
    """The strategy cannot run in this deployment (missing index, reranker, or model)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class LexicalSearch(Protocol):
    """BM25 search over chunk text (Elasticsearch), always filtered by tenant and knowledge base."""

    async def search(
        self, scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
    ) -> Ranked: ...


@dataclass(frozen=True, slots=True)
class GraphResult:
    ranked: Ranked
    matched_entities: list[str]
    related_entities: list[str]


class GraphSearch(Protocol):
    """Entity-graph search (Neo4j), always filtered by tenant and knowledge base."""

    async def search(
        self, scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
    ) -> GraphResult: ...


class Reranker(Protocol):
    model: str
    simulated: bool

    def score(self, query: str, passages: list[str]) -> list[float]: ...


@dataclass(slots=True)
class Usage:
    """Model usage reported by the LLM gateway, summed over the calls of one strategy or answer."""

    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    cost_basis: str = "none"
    simulated: bool = False
    models: list[str] = field(default_factory=list)

    def add_completion(self, completion: dict[str, Any]) -> None:
        nexus = completion.get("nexus") or {}
        usage = completion.get("usage") or {}
        cost = nexus.get("cost") or {}
        self.model_calls += 1
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        self.cost_usd += Decimal(str(cost.get("amount_usd") or "0"))
        self.cost_basis = str(cost.get("basis") or self.cost_basis)
        self.simulated = self.simulated or bool(nexus.get("simulated"))
        alias = str(nexus.get("model_alias") or completion.get("model") or "")
        if alias and alias not in self.models:
            self.models.append(alias)

    def merge(self, other: Usage) -> None:
        self.model_calls += other.model_calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_usd += other.cost_usd
        if other.model_calls:
            self.cost_basis = other.cost_basis
        self.simulated = self.simulated or other.simulated
        for alias in other.models:
            if alias not in self.models:
                self.models.append(alias)


@dataclass(slots=True)
class Step:
    name: str
    detail: dict[str, Any]
    latency_ms: int


class Steps(list[Step]):
    """The intermediate steps of a strategy, in order, for display and evaluation records."""

    def record(self, name: str, started: float, **detail: Any) -> None:
        self.append(Step(name, detail, int((time.perf_counter() - started) * 1000)))


@dataclass(frozen=True, slots=True)
class RetrievalParams:
    top_k: int = 5
    score_threshold: float | None = None
    rerank: bool = False
    # Hits fetched before fusion, grading, or reranking.
    candidates: int = 20
    query_variants: int = 3
    model: str | None = None
    reasoning_effort: str | None = None


@dataclass(slots=True)
class RetrievalContext:
    session: AsyncSession
    settings: Settings
    index: VectorIndex
    scope: TenantScope
    knowledge_bases: list[KnowledgeBase]
    # The gateway and the caller's credential (or an evaluation run's delegation); None without model access.
    gateway: GatewayClient | None = None
    credential: dict[str, str] | None = None
    lexical: LexicalSearch | None = None
    graph: GraphSearch | None = None
    reranker: Reranker | None = None


@dataclass(slots=True)
class StrategyRun:
    strategy: str
    passages: list[Passage]
    steps: Steps
    usage: Usage
    warnings: list[str]
    retrieval_latency_ms: int
    answer: AnswerOutcome | None = None
