"""Execution of evaluation runs by the knowledge worker (EVAL-003, ADR-0035).

A run evaluates every dataset item with every selected strategy and stores one `EvaluationResult` per pair. The
worker claims the run, re-validates the requester's delegation with the control plane, and then works through
the missing (item, strategy) pairs. Results are written one at a time with `ON CONFLICT DO NOTHING` on the unique
(run, item, strategy) key, so a crash, a retry, or a resume continues where it stopped without duplicates.

Each result records the ranked passages with their document IDs and texts, the answer and its citations, the
deterministic metrics (computed by `scoring.metrics_from_record` from exactly those stored fields, so exports
can be checked), optional LLM-as-a-judge metrics, latency, and the model usage reported by the gateway. A
strategy that cannot run or fails becomes an error result; a revoked or expired delegation fails the run.
Cancellation is checked before every result. The finished run stores per-strategy aggregates
(`scoring.summarize`), and its delegation token is deleted.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_knowledge.answering import AnswerOutcome, GatewayClient, Passage
from nexus_knowledge.config import Settings
from nexus_knowledge.evaluation.delegation import QUERY_SCOPE
from nexus_knowledge.evaluation.judge import JudgeInput, judge
from nexus_knowledge.evaluation.references import relevant_keys
from nexus_knowledge.evaluation.scoring import ResultFacts, metrics_from_record, summarize
from nexus_knowledge.ingestion import WORKER_ACTOR
from nexus_knowledge.models import (
    EvaluationItem,
    EvaluationResult,
    EvaluationRun,
    KnowledgeBase,
    OutboxEvent,
)
from nexus_knowledge.retrieval.base import (
    GraphSearch,
    LexicalSearch,
    RetrievalContext,
    RetrievalParams,
    StrategyRun,
    StrategyUnavailableError,
)
from nexus_knowledge.retrieval.rerank import get_reranker
from nexus_knowledge.retrieval.strategies import STRATEGIES, answer_with_strategy, total_usage
from nexus_knowledge.secrets_box import SecretBox, SecretBoxError
from nexus_knowledge.vectors import TenantScope, VectorIndex
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError
from nexus_service.outbox import enqueue_audit_event

logger = structlog.get_logger(__name__)

# Problems from the gateway or the control plane that mean the delegation no longer works.
_LOST_DELEGATION = {"delegation_revoked", "session_revoked", "token_expired", "invalid_token"}


class Authorizer(Protocol):
    async def authorize(
        self, token: str, *, organization_id: uuid.UUID | None, workspace_id: uuid.UUID | None
    ) -> AuthContext: ...


@dataclass
class RunnerDeps:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    index: VectorIndex
    gateway: GatewayClient
    authorizer: Authorizer
    lexical: LexicalSearch | None = None
    graph: GraphSearch | None = None


@dataclass(frozen=True, slots=True)
class _Run:
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    dataset_id: uuid.UUID
    strategies: list[str]
    knowledge_base_ids: list[uuid.UUID]
    config: dict[str, Any]
    delegation: str | None
    delegation_expires_at: datetime | None


class _DelegationLostError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _now() -> datetime:
    return datetime.now(UTC)


def _lost(exc: ProblemError) -> bool:
    return exc.status == 401 or exc.code in _LOST_DELEGATION


async def execute_run(
    deps: RunnerDeps, run_id: uuid.UUID, *, budget_seconds: float = 1200.0
) -> str:
    """Work on one run until it completes, fails, is cancelled, or must continue in a new task.

    Returns "completed", "failed", "cancelled", "skipped" (nothing to do, or another worker holds it),
    "retry" (the control plane was unreachable; the run is queued again), or "continue" (the time budget
    of one task was used up; the run is queued again and resumes from the missing results).
    """
    deadline = time.monotonic() + budget_seconds
    run = await _claim(deps, run_id)
    if run is None:
        return "skipped"
    if run.delegation is None or run.delegation_expires_at is None:
        return await _finish(
            deps, run, "failed", None, "delegation_missing", "The run has no delegation."
        )
    if run.delegation_expires_at <= _now():
        return await _finish(
            deps,
            run,
            "failed",
            None,
            "delegation_expired",
            "The run's delegation expired. Resume the run to continue with a fresh one.",
        )
    try:
        token = SecretBox(deps.settings.encryption_key_bytes).decrypt(run.delegation, run_id=run.id)
    except SecretBoxError:
        return await _finish(
            deps,
            run,
            "failed",
            None,
            "delegation_unreadable",
            "The run's delegation cannot be decrypted with the current key. Resume the run.",
        )
    try:
        auth = await deps.authorizer.authorize(
            token, organization_id=run.organization_id, workspace_id=run.workspace_id
        )
    except ProblemError as exc:
        if exc.status >= 500:
            await _release(deps, run.id)
            return "retry"
        return await _finish(
            deps,
            run,
            "failed",
            None,
            "delegation_revoked",
            f"The run's delegation is no longer valid: {exc.detail}",
        )
    if not auth.has(QUERY_SCOPE):
        return await _finish(
            deps,
            run,
            "failed",
            auth,
            "permission_denied",
            f"The requester no longer holds {QUERY_SCOPE}.",
        )

    async with deps.sessions() as session:
        items = list(
            (
                await session.scalars(
                    select(EvaluationItem)
                    .where(
                        EvaluationItem.dataset_id == run.dataset_id,
                        EvaluationItem.organization_id == run.organization_id,
                        EvaluationItem.workspace_id == run.workspace_id,
                    )
                    .order_by(EvaluationItem.position)
                )
            ).all()
        )
        knowledge_bases = list(
            (
                await session.scalars(
                    select(KnowledgeBase)
                    .where(
                        KnowledgeBase.id.in_(run.knowledge_base_ids),
                        KnowledgeBase.organization_id == run.organization_id,
                        KnowledgeBase.workspace_id == run.workspace_id,
                        KnowledgeBase.deleted_at.is_(None),
                    )
                    .order_by(KnowledgeBase.id)
                )
            ).all()
        )
        done = {
            (item_id, strategy)
            for item_id, strategy in (
                await session.execute(
                    select(EvaluationResult.item_id, EvaluationResult.strategy).where(
                        EvaluationResult.run_id == run.id
                    )
                )
            ).all()
        }
    if len(knowledge_bases) != len(run.knowledge_base_ids):
        return await _finish(
            deps,
            run,
            "failed",
            auth,
            "knowledge_base_missing",
            "A knowledge base of this run was deleted; start a new run.",
        )

    credential = {"Authorization": f"Bearer {token}"}
    for item in items:
        for strategy in run.strategies:
            if (item.id, strategy) in done:
                continue
            if await _cancel_requested(deps, run.id):
                return await _finish(deps, run, "cancelled", auth)
            if time.monotonic() > deadline:
                await _release(deps, run.id)
                return "continue"
            try:
                record = await _evaluate(deps, run, knowledge_bases, item, strategy, credential)
            except _DelegationLostError as exc:
                return await _finish(deps, run, "failed", None, "delegation_revoked", exc.detail)
            await _store(deps, run.id, record)
    return await _finish(deps, run, "completed", auth)


async def _claim(deps: RunnerDeps, run_id: uuid.UUID) -> _Run | None:
    stale = timedelta(seconds=deps.settings.stale_ingestion_seconds)
    async with deps.sessions() as session, session.begin():
        row = await session.get(EvaluationRun, run_id, with_for_update={"skip_locked": True})
        if row is None or row.deleted_at is not None:
            return None
        now = _now()
        if row.status == "running" and row.heartbeat_at and now - row.heartbeat_at < stale:
            return None  # another worker is on it
        if row.status not in {"queued", "running"}:
            return None
        row.status = "running"
        row.started_at = row.started_at or now
        row.heartbeat_at = now
        return _Run(
            id=row.id,
            organization_id=row.organization_id,
            workspace_id=row.workspace_id,
            dataset_id=row.dataset_id,
            strategies=list(row.strategies),
            knowledge_base_ids=[uuid.UUID(value) for value in row.knowledge_base_ids],
            config=dict(row.config),
            delegation=row.delegation,
            delegation_expires_at=row.delegation_expires_at,
        )


async def _release(deps: RunnerDeps, run_id: uuid.UUID) -> None:
    async with deps.sessions() as session, session.begin():
        await session.execute(
            update(EvaluationRun)
            .where(EvaluationRun.id == run_id, EvaluationRun.status == "running")
            .values(status="queued", heartbeat_at=None)
        )


async def _cancel_requested(deps: RunnerDeps, run_id: uuid.UUID) -> bool:
    async with deps.sessions() as session:
        requested = await session.scalar(
            select(EvaluationRun.cancel_requested_at).where(EvaluationRun.id == run_id)
        )
    return requested is not None


def _params(config: dict[str, Any]) -> RetrievalParams:
    return RetrievalParams(
        top_k=int(config["top_k"]),
        score_threshold=config.get("score_threshold"),
        rerank=bool(config.get("rerank", False)),
        candidates=int(config.get("candidates", 20)),
        query_variants=int(config.get("query_variants", 3)),
        model=config.get("model"),
        reasoning_effort=config.get("reasoning_effort"),
    )


def ranked_records(passages: list[Passage], relevant: set[str]) -> list[dict[str, Any]]:
    return [
        {
            "rank": passage.number,
            "chunk_id": str(passage.chunk.id),
            "chunk_index": passage.chunk.chunk_index,
            "document_id": str(passage.chunk.document_id),
            "document_title": passage.document_title,
            "filename": passage.filename,
            "version_id": str(passage.chunk.version_id),
            "version_number": passage.version_number,
            "knowledge_base_id": str(passage.chunk.knowledge_base_id),
            "section": passage.chunk.section or None,
            "page": passage.chunk.page,
            "score": round(passage.score, 6),
            "scores": {name: round(value, 6) for name, value in passage.scores.items()},
            "relevant": str(passage.chunk.document_id) in relevant,
            "text": passage.chunk.text,
            "matched_text": passage.matched_text,
        }
        for passage in passages
    ]


def _citations(answer: AnswerOutcome) -> list[dict[str, Any]]:
    by_number = {passage.number: passage for passage in answer.passages}
    return [
        {
            "number": number,
            "chunk_id": str(by_number[number].chunk.id),
            "document_id": str(by_number[number].chunk.document_id),
            "document_title": by_number[number].document_title,
            "filename": by_number[number].filename,
        }
        for number in answer.cited
        if number in by_number and answer.text
    ]


def _expected(item: EvaluationItem, resolution: dict[str, list[str]]) -> dict[str, Any]:
    references = list(item.relevant_documents)
    return {
        "expected_answer": item.expected_answer,
        "relevant_documents": references,
        "expected_evidence": list(item.expected_evidence),
        "metadata": dict(item.item_metadata),
        "resolution": {reference: list(resolution.get(reference, [])) for reference in references},
        "relevant_keys": relevant_keys(references, resolution),
    }


async def _evaluate(
    deps: RunnerDeps,
    run: _Run,
    knowledge_bases: list[KnowledgeBase],
    item: EvaluationItem,
    strategy: str,
    credential: dict[str, str],
) -> dict[str, Any]:
    config = run.config
    expected = _expected(item, dict(config.get("resolution") or {}))
    record: dict[str, Any] = {
        "id": uuid.uuid4(),
        "organization_id": run.organization_id,
        "workspace_id": run.workspace_id,
        "run_id": run.id,
        "item_id": item.id,
        "position": item.position,
        "strategy": strategy,
        "question": item.question,
        "expected": expected,
        "ranked": [],
        "citations": [],
        "metrics": {},
        "steps": [],
        "warnings": [],
    }
    started = time.perf_counter()
    result: StrategyRun
    async with deps.sessions() as session:
        ctx = RetrievalContext(
            session=session,
            settings=deps.settings,
            index=deps.index,
            scope=TenantScope(run.organization_id, run.workspace_id),
            knowledge_bases=knowledge_bases,
            gateway=deps.gateway,
            credential=credential,
            lexical=deps.lexical,
            graph=deps.graph,
            reranker=get_reranker(deps.settings),
        )
        try:
            result, answer = await answer_with_strategy(
                ctx,
                strategy,
                item.question,
                _params(config),
                mode=str(config["mode"]),
                max_tokens=int(config["max_tokens"]),
            )
        except StrategyUnavailableError as exc:
            return _error(record, exc.code, exc.detail, started)
        except ProblemError as exc:
            if _lost(exc):
                raise _DelegationLostError(exc.code, exc.detail) from exc
            return _error(record, exc.code, exc.detail, started)
        except Exception:  # one failing pair must not stop the run; the error is recorded
            logger.exception("evaluation_strategy_failed", run_id=str(run.id), strategy=strategy)
            return _error(record, "strategy_failed", "The strategy failed unexpectedly.", started)
    latency_ms = int((time.perf_counter() - started) * 1000)
    relevant = set(expected["relevant_keys"])
    ranked = ranked_records(result.passages, relevant)
    citations = _citations(answer)
    usage = total_usage(result)
    record.update(
        status="ok",
        ranked=ranked,
        answer_status=answer.status,
        answer=answer.text,
        answer_model=answer.model,
        citations=citations,
        metrics=metrics_from_record(ranked, citations, expected, int(config["top_k"])),
        steps=[
            {"name": s.name, "detail": s.detail, "latency_ms": s.latency_ms} for s in result.steps
        ],
        warnings=[*result.warnings, *answer.warnings],
        latency_ms=latency_ms,
        retrieval_latency_ms=result.retrieval_latency_ms,
        model_calls=usage.model_calls,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=usage.cost_usd,
        usage_simulated=usage.simulated,
    )
    judge_model = config.get("judge_model")
    if judge_model:
        try:
            record["judge"] = await judge(
                deps.gateway,
                credential,
                str(run.workspace_id),
                str(judge_model),
                JudgeInput(item.question, answer.text, answer.passages, answer.cited),
            )
        except ProblemError as exc:
            raise _DelegationLostError(exc.code, exc.detail) from exc
    return record


def _error(record: dict[str, Any], code: str, detail: str, started: float) -> dict[str, Any]:
    record.update(
        status="error",
        error_code=code[:64],
        error_message=detail[:500],
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return record


async def _store(deps: RunnerDeps, run_id: uuid.UUID, record: dict[str, Any]) -> None:
    async with deps.sessions() as session, session.begin():
        inserted = await session.execute(
            insert(EvaluationResult)
            .values(**record)
            .on_conflict_do_nothing(index_elements=["run_id", "item_id", "strategy"])
            .returning(EvaluationResult.id)
        )
        added = inserted.scalar_one_or_none() is not None
        values: dict[str, Any] = {"heartbeat_at": _now()}
        if added and record["status"] == "ok":
            values["completed"] = EvaluationRun.completed + 1
        elif added:
            values["failed"] = EvaluationRun.failed + 1
        await session.execute(
            update(EvaluationRun).where(EvaluationRun.id == run_id).values(**values)
        )


def _facts(rows: list[EvaluationResult]) -> list[ResultFacts]:
    return [
        ResultFacts(
            strategy=row.strategy,
            status=row.status,
            error_code=row.error_code,
            answer_status=row.answer_status,
            metrics=row.metrics,
            judge=row.judge,
            latency_ms=row.latency_ms,
            retrieval_latency_ms=row.retrieval_latency_ms,
            model_calls=row.model_calls,
            prompt_tokens=row.prompt_tokens,
            completion_tokens=row.completion_tokens,
            cost_usd=Decimal(row.cost_usd),
        )
        for row in rows
    ]


async def summary_of(session: AsyncSession, run: EvaluationRun) -> dict[str, Any]:
    rows = list(
        (
            await session.scalars(
                select(EvaluationResult)
                .where(EvaluationResult.run_id == run.id)
                .order_by(EvaluationResult.position, EvaluationResult.strategy)
            )
        ).all()
    )
    labels = {key: info.label for key, info in STRATEGIES.items()}
    return summarize(list(run.strategies), labels, _facts(rows))


async def _finish(
    deps: RunnerDeps,
    run: _Run,
    status: str,
    auth: AuthContext | None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> str:
    async with deps.sessions() as session, session.begin():
        row = await session.get(EvaluationRun, run.id, with_for_update=True)
        if row is None:
            return "skipped"
        counts = dict(
            (
                await session.execute(
                    select(EvaluationResult.status, func.count())
                    .where(EvaluationResult.run_id == run.id)
                    .group_by(EvaluationResult.status)
                )
            ).all()
        )
        now = _now()
        row.status = status
        row.completed = int(counts.get("ok", 0))
        row.failed = int(counts.get("error", 0))
        row.summary = await summary_of(session, row)
        row.error_code = error_code
        row.error_message = error_message[:500] if error_message else None
        row.finished_at = now
        row.heartbeat_at = now
        # The delegation is only needed while the run works; resuming requests a fresh one.
        row.delegation = None
        row.delegation_expires_at = None
        enqueue_audit_event(
            session,
            OutboxEvent,
            auth=auth,
            actor=None if auth is not None else WORKER_ACTOR,
            action=f"evaluation.run_{status}",
            organization_id=run.organization_id,
            workspace_id=run.workspace_id,
            outcome="success" if status != "failed" else "failure",
            resource_type="evaluation_run",
            resource_id=run.id,
            metadata={
                "results": row.completed,
                "errors": row.failed,
                "total": row.total,
                **({"error_code": error_code} if error_code else {}),
            },
        )
    logger.info("evaluation_run_finished", run_id=str(run.id), status=status, error_code=error_code)
    return status
