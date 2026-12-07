"""Request and response schemas of the knowledge engine API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nexus_service.schemas import PartialUpdate, Strict

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Strategy = Literal["fixed", "recursive", "token", "markdown", "code", "parent_child"]
RetrievalStrategy = Literal[
    "classic", "rerank", "multi_query", "rag_fusion", "hybrid", "self_rag", "corrective", "graph"
]
VersionStatus = Literal["pending", "processing", "ready", "failed"]
ReasoningEffort = Literal["none", "low", "medium", "high"]


class KnowledgeBaseCreate(Strict):
    workspace_id: uuid.UUID
    name: Name
    description: str = Field(default="", max_length=1000)
    chunking_strategy: Strategy = "recursive"
    chunk_size: int | None = Field(
        default=None, description="Characters (tokens for the token strategy)."
    )
    chunk_overlap: int | None = None
    parent_chunk_size: int | None = Field(
        default=None,
        description="Parent-child strategy only: parent size in characters (default 1600).",
    )
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class KnowledgeBaseUpdate(PartialUpdate):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=1000)
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class EmbeddingOut(BaseModel):
    backend: str
    model: str
    dimension: int
    simulated: bool


class ChunkingOut(BaseModel):
    strategy: Strategy
    size: int
    overlap: int
    unit: Literal["characters", "tokens"]
    parent_size: int | None = None


class KnowledgeBaseOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    embedding: EmbeddingOut
    chunking: ChunkingOut
    score_threshold: float
    document_count: int
    ready_document_count: int
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    filename: str
    media_type: str
    size_bytes: int
    content_hash: str
    status: VersionStatus
    stage: str
    progress: int
    attempts: int
    chunk_count: int
    character_count: int
    page_count: int | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    knowledge_base_id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    current_version: VersionOut | None
    latest_version: VersionOut | None
    created_at: datetime
    updated_at: datetime


class DocumentPage(BaseModel):
    count: int
    results: list[DocumentOut]


class UploadResult(BaseModel):
    document: DocumentOut
    version: VersionOut
    deduplicated: bool


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    section: str
    page: int | None
    text: str
    token_count: int
    start_offset: int
    end_offset: int


class ChunkPage(BaseModel):
    count: int
    results: list[ChunkOut]


class QueryRequest(Strict):
    workspace_id: uuid.UUID
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    knowledge_base_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=20,
        description="Defaults to every knowledge base in the workspace.",
    )
    mode: Literal["generative", "extractive"] = "generative"
    top_k: int = Field(default=5, ge=1, le=20)
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    model: str | None = Field(
        default=None, max_length=64, description="Model alias; omitted routes automatically."
    )
    max_tokens: int = Field(default=800, ge=64, le=4096)
    reasoning_effort: ReasoningEffort | None = None
    strategy: RetrievalStrategy = Field(
        default="classic", description="Retrieval strategy (see GET /api/v1/knowledge/strategies)."
    )
    rerank: bool = Field(default=False, description="Rerank the candidates with the cross-encoder.")


class Citation(BaseModel):
    number: int
    chunk_id: uuid.UUID
    chunk_index: int
    document_id: uuid.UUID
    document_title: str
    filename: str
    version_id: uuid.UUID
    version_number: int
    knowledge_base_id: uuid.UUID
    section: str | None
    page: int | None
    source_url: str | None
    passage: str
    matched_passage: str | None = Field(
        default=None,
        description="Parent-child chunking: the child chunk that matched, inside this parent passage.",
    )
    score: float
    scores: dict[str, float] = Field(
        default_factory=dict,
        description="Scores behind the ranking by source: dense, bm25, rrf, rerank, graph.",
    )


class AnswerModel(BaseModel):
    alias: str
    provider_kind: str
    simulated: bool


class AnswerUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    cost_usd: str
    cost_basis: str


class RetrievalInfo(BaseModel):
    top_k: int
    score_threshold: float | None
    knowledge_base_ids: list[uuid.UUID]
    passages: int
    embedding_simulated: bool
    latency_ms: int
    strategy: RetrievalStrategy = "classic"
    rerank: bool = False
    steps: list[StrategyStep] = Field(default_factory=list)


class QueryResponse(BaseModel):
    status: Literal["answered", "insufficient_evidence"]
    mode: Literal["generative", "extractive"]
    answer: str | None
    citations: list[Citation]
    sources: list[Citation]
    model: AnswerModel | None
    usage: AnswerUsage | None
    warnings: list[str]
    retrieval: RetrievalInfo
    latency_ms: int


class StrategyStep(BaseModel):
    name: str
    detail: dict[str, Any]
    latency_ms: int


class StrategyInfoOut(BaseModel):
    key: RetrievalStrategy
    label: str
    description: str
    uses_model: bool
    requires: Literal["lexical", "graph"] | None
    available: bool
    unavailable_reason: str | None


class PlaygroundRequest(Strict):
    workspace_id: uuid.UUID
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    knowledge_base_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=20,
        description="Defaults to every knowledge base in the workspace.",
    )
    strategies: list[RetrievalStrategy] = Field(min_length=1, max_length=8)
    mode: Literal["generative", "extractive"] = "extractive"
    top_k: int = Field(default=5, ge=1, le=20)
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    rerank: bool = False
    candidates: int = Field(
        default=20, ge=5, le=100, description="Hits retrieved before fusion, grading, or reranking."
    )
    query_variants: int = Field(default=3, ge=1, le=5)
    model: str | None = Field(
        default=None, max_length=64, description="Model alias; omitted routes automatically."
    )
    max_tokens: int = Field(default=800, ge=64, le=4096)
    reasoning_effort: ReasoningEffort | None = None


class StrategyUsage(BaseModel):
    model_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: str
    cost_basis: str
    simulated: bool
    models: list[str]


class ProblemOut(BaseModel):
    code: str
    detail: str


class PlaygroundResult(BaseModel):
    strategy: RetrievalStrategy
    label: str
    status: Literal["answered", "insufficient_evidence", "unavailable", "error"]
    answer: str | None
    citations: list[Citation]
    sources: list[Citation]
    steps: list[StrategyStep]
    model: AnswerModel | None
    retrieval_usage: StrategyUsage
    answer_usage: StrategyUsage
    usage: StrategyUsage = Field(description="Retrieval and answer together.")
    retrieval_latency_ms: int
    latency_ms: int
    warnings: list[str]
    error: ProblemOut | None


class PlaygroundResponse(BaseModel):
    question: str
    mode: Literal["generative", "extractive"]
    top_k: int
    rerank: bool
    knowledge_base_ids: list[uuid.UUID]
    embedding_simulated: bool
    results: list[PlaygroundResult]
    latency_ms: int
