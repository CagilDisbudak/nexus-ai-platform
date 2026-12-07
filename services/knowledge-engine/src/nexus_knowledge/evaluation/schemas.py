"""Request and response schemas of the evaluation API (EVAL-002 to EVAL-004, ADR-0035)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from nexus_knowledge.schemas import (
    AnswerModel,
    ProblemOut,
    ReasoningEffort,
    RetrievalStrategy,
)
from nexus_service.schemas import PartialUpdate, Strict

DatasetName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
RunStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
MAX_METADATA_CHARACTERS = 4000


class EvaluationItemIn(Strict):
    """One labeled question. Relevant documents are filenames, titles, or document IDs."""

    question: Question
    expected_answer: str = Field(default="", max_length=4000)
    relevant_documents: list[Reference] = Field(default_factory=list, max_length=20)
    expected_evidence: list[Evidence] = Field(default_factory=list, max_length=20)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("expected_answer")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("relevant_documents", "expected_evidence")
    @classmethod
    def _unique(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))

    @field_validator("metadata")
    @classmethod
    def _small(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False)) > MAX_METADATA_CHARACTERS:
            raise ValueError(
                f"Metadata is limited to {MAX_METADATA_CHARACTERS} characters of JSON."
            )
        return value


class DatasetCreate(Strict):
    workspace_id: uuid.UUID
    name: DatasetName
    description: str = Field(default="", max_length=1000)
    items: list[EvaluationItemIn] = Field(default_factory=list)


class DatasetUpdate(PartialUpdate):
    name: DatasetName | None = None
    description: str | None = Field(default=None, max_length=1000)


class ItemsCreate(Strict):
    items: list[EvaluationItemIn] = Field(min_length=1)


class DatasetOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    source: Literal["manual", "import", "sample"]
    item_count: int
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class DatasetPage(BaseModel):
    count: int
    results: list[DatasetOut]


class ItemOut(BaseModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    position: int
    question: str
    expected_answer: str
    relevant_documents: list[str]
    expected_evidence: list[str]
    metadata: dict[str, Any]
    created_at: datetime


class ItemPage(BaseModel):
    count: int
    results: list[ItemOut]


class ImportResult(BaseModel):
    dataset: DatasetOut
    imported: int
    format: Literal["json", "jsonl", "csv"]


class SampleRequest(Strict):
    workspace_id: uuid.UUID


class SampleDocument(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: str
    deduplicated: bool


class SampleResult(BaseModel):
    knowledge_base_id: uuid.UUID
    knowledge_base_name: str
    knowledge_base_created: bool
    documents: list[SampleDocument]
    dataset: DatasetOut
    dataset_created: bool


class RunCreate(Strict):
    workspace_id: uuid.UUID
    dataset_id: uuid.UUID
    name: str | None = Field(default=None, max_length=200)
    knowledge_base_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    strategies: list[RetrievalStrategy] = Field(min_length=1, max_length=8)
    top_k: int = Field(default=5, ge=1, le=20, description="K of the ranking metrics as well.")
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    rerank: bool = False
    candidates: int = Field(
        default=20, ge=5, le=100, description="Hits retrieved before fusion, grading, or reranking."
    )
    query_variants: int = Field(default=3, ge=1, le=5)
    mode: Literal["extractive", "generative"] = "extractive"
    model: str | None = Field(
        default=None,
        max_length=64,
        description="Answer and strategy model alias (default routing).",
    )
    judge_model: str | None = Field(
        default=None,
        max_length=64,
        description="Model alias of the LLM-as-a-judge; omitted, no judge metrics are computed.",
    )
    max_tokens: int = Field(default=800, ge=64, le=4096)
    reasoning_effort: ReasoningEffort | None = None


class RunConfigOut(BaseModel):
    top_k: int
    score_threshold: float | None
    rerank: bool
    candidates: int
    query_variants: int
    mode: Literal["extractive", "generative"]
    model: str | None
    judge_model: str | None
    max_tokens: int
    reasoning_effort: ReasoningEffort | None
    embedding_simulated: bool


class StrategyProgress(BaseModel):
    strategy: RetrievalStrategy
    completed: int
    errors: int


class RunProgress(BaseModel):
    completed: int
    failed: int
    total: int
    percent: float
    by_strategy: list[StrategyProgress]


class RunOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    dataset_id: uuid.UUID
    dataset_name: str
    name: str
    status: RunStatus
    knowledge_base_ids: list[uuid.UUID]
    strategies: list[RetrievalStrategy]
    config: RunConfigOut
    progress: RunProgress
    summary: dict[str, Any] | None = Field(
        description="Per-strategy aggregates over the stored results (null while queued or running)."
    )
    warnings: list[str]
    error: ProblemOut | None
    delegation_expires_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    cancel_requested_at: datetime | None


class RunPage(BaseModel):
    count: int
    results: list[RunOut]


class RankedPassageOut(BaseModel):
    rank: int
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
    score: float
    scores: dict[str, float]
    relevant: bool = Field(
        description="Whether the passage's document is a labeled relevant document."
    )
    text: str
    matched_text: str | None


class CitedOut(BaseModel):
    number: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str


class MetricsOut(BaseModel):
    """Deterministic metrics (definitions in `evaluation/metrics.py`); null when undefined."""

    k: int | None = None
    precision_at_k: float | None = None
    recall_at_k: float | None = None
    mrr: float | None = None
    ndcg_at_k: float | None = None
    evidence_recall: float | None = None
    citation_correctness: float | None = None


class JudgeMetricsOut(BaseModel):
    answer_relevance: float | None = None
    faithfulness: float | None = None
    context_relevance: float | None = None


class JudgeOut(BaseModel):
    """LLM-as-a-judge: scores written by a language model, not deterministic measurements."""

    method: Literal["llm_as_a_judge"] = "llm_as_a_judge"
    requested_model: str
    model: str | None
    provider_kind: str | None
    simulated: bool
    metrics: JudgeMetricsOut
    details: dict[str, Any]
    warnings: list[str]
    error: ProblemOut | None
    model_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: str
    latency_ms: int


class ExpectedOut(BaseModel):
    """The labels a result was scored against, as they were when it was computed."""

    expected_answer: str
    relevant_documents: list[str]
    expected_evidence: list[str]
    metadata: dict[str, Any]
    resolution: dict[str, list[str]] = Field(
        description="Each relevant document reference and the document IDs it matched in this run."
    )
    relevant_keys: list[str] = Field(
        description="Relevance labels used by the metrics: matched document IDs, plus "
        "`unresolved:<reference>` for references that matched no document (never retrievable)."
    )


class ResultOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    item_id: uuid.UUID
    position: int
    strategy: RetrievalStrategy
    status: Literal["ok", "error"]
    question: str
    expected: ExpectedOut
    ranked: list[RankedPassageOut]
    answer_status: Literal["answered", "insufficient_evidence"] | None
    answer: str | None
    citations: list[CitedOut]
    answer_model: AnswerModel | None
    metrics: MetricsOut
    judge: JudgeOut | None
    steps: list[dict[str, Any]]
    warnings: list[str]
    latency_ms: int
    retrieval_latency_ms: int
    model_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: str
    usage_simulated: bool
    error: ProblemOut | None
    created_at: datetime


class ResultPage(BaseModel):
    count: int
    results: list[ResultOut]
