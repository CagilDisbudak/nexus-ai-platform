"""RAG evaluation API: datasets, the bundled benchmark, runs, results, and exports (EVAL-002 to EVAL-004).

Datasets and runs belong to one workspace; every lookup loads the row and authorizes against its organization and
workspace, so callers elsewhere get 404. Viewing needs `evaluation:read`; changing datasets and starting, cancelling,
resuming, or deleting runs needs `evaluation:manage`, and runs also need `knowledge:query`. Runs execute in the
knowledge worker with a delegation token (ADR-0022, ADR-0035).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
import structlog
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_common.ids import uuid7
from nexus_knowledge.api.bases import add_knowledge_base
from nexus_knowledge.api.deps import (
    MANAGE,
    QUERY,
    audit,
    authorize,
    get_session,
    get_state,
)
from nexus_knowledge.api.documents import add_document
from nexus_knowledge.api.playground import load_knowledge_bases
from nexus_knowledge.evaluation.datasets import DatasetFileError, parse_items
from nexus_knowledge.evaluation.delegation import MODEL_SCOPE, QUERY_SCOPE
from nexus_knowledge.evaluation.exports import (
    csv_export,
    item_out,
    json_export,
    result_out,
    run_out,
)
from nexus_knowledge.evaluation.references import resolution_warnings, resolve_references
from nexus_knowledge.evaluation.schemas import (
    DatasetCreate,
    DatasetOut,
    DatasetPage,
    DatasetUpdate,
    EvaluationItemIn,
    ImportResult,
    ItemOut,
    ItemPage,
    ItemsCreate,
    ResultOut,
    ResultPage,
    RunCreate,
    RunOut,
    RunPage,
    SampleDocument,
    SampleRequest,
    SampleResult,
)
from nexus_knowledge.models import (
    EvaluationDataset,
    EvaluationItem,
    EvaluationResult,
    EvaluationRun,
    KnowledgeBase,
)
from nexus_knowledge.retrieval.strategies import STRATEGIES
from nexus_knowledge.schemas import KnowledgeBaseCreate
from nexus_knowledge.secrets_box import SecretBox
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError, not_found

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/knowledge/evaluations", tags=["evaluations"])
Session = Annotated[AsyncSession, Depends(get_session)]

READ_EVALUATIONS = "evaluation:read"
MANAGE_EVALUATIONS = "evaluation:manage"
SAMPLE_KNOWLEDGE_BASE = "Banking policies (sample)"
SAMPLE_DATASET = "Banking policies benchmark (sample)"
SAMPLE_DIRECTORY = "rag-benchmark"
MAX_IMPORT_BYTES = 5 * 1_048_576
DELEGATION_TTL_SECONDS = 3600


def _dataset_out(dataset: EvaluationDataset) -> DatasetOut:
    return DatasetOut.model_validate(dataset, from_attributes=True)


async def _dataset_for(
    request: Request, session: AsyncSession, dataset_id: uuid.UUID, permission: str
) -> tuple[EvaluationDataset, AuthContext]:
    dataset = await session.get(EvaluationDataset, dataset_id)
    if dataset is None or dataset.deleted_at is not None:
        raise not_found("Dataset not found.")
    auth = await authorize(
        request,
        permission,
        workspace_id=dataset.workspace_id,
        organization_id=dataset.organization_id,
        feature="evaluations",
    )
    return dataset, auth


async def _run_for(
    request: Request, session: AsyncSession, run_id: uuid.UUID, permission: str
) -> tuple[EvaluationRun, AuthContext]:
    run = await session.get(EvaluationRun, run_id)
    if run is None or run.deleted_at is not None:
        raise not_found("Evaluation run not found.")
    auth = await authorize(
        request,
        permission,
        workspace_id=run.workspace_id,
        organization_id=run.organization_id,
        feature="evaluations",
    )
    return run, auth


def _require(auth: AuthContext, permission: str) -> None:
    if not auth.has(permission):
        raise ProblemError(
            403, "permission_denied", f"You need the {permission} permission for this action."
        )


async def _add_items(
    session: AsyncSession,
    dataset: EvaluationDataset,
    items: list[EvaluationItemIn],
    max_items: int,
) -> list[EvaluationItem]:
    if len(items) > max_items - dataset.item_count:
        raise ProblemError(
            400,
            "too_many_items",
            f"A dataset holds at most {max_items} items; it has {dataset.item_count}.",
        )
    with session.no_autoflush:
        last = await session.scalar(
            select(func.max(EvaluationItem.position)).where(EvaluationItem.dataset_id == dataset.id)
        )
    start = (last or 0) + 1
    rows = [
        EvaluationItem(
            id=uuid7(),
            organization_id=dataset.organization_id,
            workspace_id=dataset.workspace_id,
            dataset_id=dataset.id,
            position=start + offset,
            question=item.question,
            expected_answer=item.expected_answer,
            relevant_documents=list(item.relevant_documents),
            expected_evidence=list(item.expected_evidence),
            item_metadata=dict(item.metadata),
        )
        for offset, item in enumerate(items)
    ]
    session.add_all(rows)
    dataset.item_count += len(rows)
    dataset.updated_at = datetime.now(UTC)
    return rows


async def _new_dataset(
    session: AsyncSession,
    auth: AuthContext,
    *,
    name: str,
    description: str,
    source: str,
    items: list[EvaluationItemIn],
    max_items: int,
    action: str,
) -> EvaluationDataset:
    organization_id, workspace_id, _ = auth.workspace_scope()
    taken = await session.scalar(
        select(func.count())
        .select_from(EvaluationDataset)
        .where(
            EvaluationDataset.workspace_id == workspace_id,
            EvaluationDataset.name == name,
            EvaluationDataset.deleted_at.is_(None),
        )
    )
    if taken:
        raise ProblemError(
            409, "conflict", f"A dataset named {name!r} already exists in this workspace."
        )
    dataset = EvaluationDataset(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        name=name,
        description=description.strip(),
        source=source,
        item_count=0,
        created_by=auth.user_id,
    )
    session.add(dataset)
    await _add_items(session, dataset, items, max_items)
    audit(
        session,
        auth=auth,
        action=action,
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        metadata={"name": name, "items": len(items), "source": source},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ProblemError(
            409, "conflict", f"A dataset named {name!r} already exists in this workspace."
        ) from exc
    await session.refresh(dataset)
    return dataset


# --- Datasets ---------------------------------------------------------------------------------------------


@router.post("/datasets", response_model=DatasetOut, status_code=201)
async def create_dataset(request: Request, session: Session, body: DatasetCreate) -> DatasetOut:
    auth = await authorize(
        request, MANAGE_EVALUATIONS, workspace_id=body.workspace_id, feature="evaluations"
    )
    dataset = await _new_dataset(
        session,
        auth,
        name=body.name,
        description=body.description,
        source="manual",
        items=body.items,
        max_items=get_state(request).settings.evaluation_max_items,
        action="evaluation.dataset_created",
    )
    return _dataset_out(dataset)


@router.post("/datasets/import", response_model=ImportResult, status_code=201)
async def import_dataset(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Form()],
    name: Annotated[str, Form(min_length=1, max_length=120)],
    file: Annotated[UploadFile, File(description="JSON array, JSONL, or CSV of dataset items.")],
    description: Annotated[str, Form(max_length=1000)] = "",
    file_format: Annotated[
        Literal["json", "jsonl", "csv"] | None,
        Form(alias="format", description="Defaults to the file extension or content."),
    ] = None,
) -> ImportResult:
    auth = await authorize(
        request, MANAGE_EVALUATIONS, workspace_id=workspace_id, feature="evaluations"
    )
    data = await file.read(MAX_IMPORT_BYTES + 1)
    if len(data) > MAX_IMPORT_BYTES:
        raise ProblemError(413, "file_too_large", "Dataset files are limited to 5 MiB.")
    try:
        detected, items = parse_items(file.filename or "dataset", data, file_format)
    except DatasetFileError as exc:
        raise ProblemError(
            400,
            exc.code,
            str(exc),
            errors=[
                {"field": f"row {error.row}", "code": "invalid", "message": error.message}
                for error in exc.errors
            ],
        ) from exc
    dataset = await _new_dataset(
        session,
        auth,
        name=name.strip(),
        description=description,
        source="import",
        items=items,
        max_items=get_state(request).settings.evaluation_max_items,
        action="evaluation.dataset_imported",
    )
    return ImportResult(dataset=_dataset_out(dataset), imported=len(items), format=detected)


@router.get("/datasets", response_model=DatasetPage)
async def list_datasets(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DatasetPage:
    auth = await authorize(
        request, READ_EVALUATIONS, workspace_id=workspace_id, feature="evaluations"
    )
    organization_id, workspace, _ = auth.workspace_scope()
    query = select(EvaluationDataset).where(
        EvaluationDataset.organization_id == organization_id,
        EvaluationDataset.workspace_id == workspace,
        EvaluationDataset.deleted_at.is_(None),
    )
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.scalars(
        query.order_by(EvaluationDataset.updated_at.desc(), EvaluationDataset.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return DatasetPage(count=count, results=[_dataset_out(row) for row in rows])


@router.get("/datasets/{dataset_id}", response_model=DatasetOut)
async def get_dataset(request: Request, session: Session, dataset_id: uuid.UUID) -> DatasetOut:
    dataset, _ = await _dataset_for(request, session, dataset_id, READ_EVALUATIONS)
    return _dataset_out(dataset)


@router.patch("/datasets/{dataset_id}", response_model=DatasetOut)
async def update_dataset(
    request: Request, session: Session, dataset_id: uuid.UUID, body: DatasetUpdate
) -> DatasetOut:
    dataset, auth = await _dataset_for(request, session, dataset_id, MANAGE_EVALUATIONS)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is not None:
        dataset.name = changes["name"]
    if "description" in changes and changes["description"] is not None:
        dataset.description = changes["description"].strip()
    dataset.updated_at = datetime.now(UTC)
    audit(
        session,
        auth=auth,
        action="evaluation.dataset_updated",
        organization_id=dataset.organization_id,
        workspace_id=dataset.workspace_id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        metadata={"fields": sorted(changes)},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", "A dataset with this name already exists in this workspace."
        ) from exc
    await session.refresh(dataset)
    return _dataset_out(dataset)


@router.delete("/datasets/{dataset_id}", status_code=204)
async def delete_dataset(request: Request, session: Session, dataset_id: uuid.UUID) -> Response:
    dataset, auth = await _dataset_for(request, session, dataset_id, MANAGE_EVALUATIONS)
    dataset.deleted_at = datetime.now(UTC)
    audit(
        session,
        auth=auth,
        action="evaluation.dataset_deleted",
        organization_id=dataset.organization_id,
        workspace_id=dataset.workspace_id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        metadata={"name": dataset.name},
    )
    await session.commit()
    return Response(status_code=204)


@router.get("/datasets/{dataset_id}/items", response_model=ItemPage)
async def list_items(
    request: Request,
    session: Session,
    dataset_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ItemPage:
    dataset, _ = await _dataset_for(request, session, dataset_id, READ_EVALUATIONS)
    rows = await session.scalars(
        select(EvaluationItem)
        .where(EvaluationItem.dataset_id == dataset.id)
        .order_by(EvaluationItem.position)
        .limit(limit)
        .offset(offset)
    )
    return ItemPage(
        count=dataset.item_count, results=[ItemOut.model_validate(item_out(row)) for row in rows]
    )


@router.post("/datasets/{dataset_id}/items", response_model=ItemPage, status_code=201)
async def add_items(
    request: Request, session: Session, dataset_id: uuid.UUID, body: ItemsCreate
) -> ItemPage:
    dataset, auth = await _dataset_for(request, session, dataset_id, MANAGE_EVALUATIONS)
    rows = await _add_items(
        session, dataset, body.items, get_state(request).settings.evaluation_max_items
    )
    audit(
        session,
        auth=auth,
        action="evaluation.dataset_updated",
        organization_id=dataset.organization_id,
        workspace_id=dataset.workspace_id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        metadata={"items_added": len(rows)},
    )
    await session.commit()
    for row in rows:
        await session.refresh(row)
    return ItemPage(
        count=len(rows), results=[ItemOut.model_validate(item_out(row)) for row in rows]
    )


@router.delete("/datasets/{dataset_id}/items/{item_id}", status_code=204)
async def delete_item(
    request: Request, session: Session, dataset_id: uuid.UUID, item_id: uuid.UUID
) -> Response:
    dataset, auth = await _dataset_for(request, session, dataset_id, MANAGE_EVALUATIONS)
    item = await session.get(EvaluationItem, item_id)
    if item is None or item.dataset_id != dataset.id:
        raise not_found("Item not found.")
    used = await session.scalar(
        select(func.count())
        .select_from(EvaluationResult)
        .where(EvaluationResult.item_id == item.id)
    )
    if used:
        raise ProblemError(
            409,
            "item_in_use",
            "Evaluation results refer to this item; delete those runs first or create a new dataset.",
        )
    await session.delete(item)
    dataset.item_count -= 1
    dataset.updated_at = datetime.now(UTC)
    audit(
        session,
        auth=auth,
        action="evaluation.dataset_updated",
        organization_id=dataset.organization_id,
        workspace_id=dataset.workspace_id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        metadata={"item_removed": str(item_id)},
    )
    await session.commit()
    return Response(status_code=204)


@router.post("/samples/banking-policies", response_model=SampleResult)
async def install_sample(request: Request, session: Session, body: SampleRequest) -> SampleResult:
    """Install the bundled benchmark: a knowledge base of synthetic policies and its labeled dataset."""
    auth = await authorize(
        request, MANAGE_EVALUATIONS, workspace_id=body.workspace_id, feature="evaluations"
    )
    _require(auth, MANAGE)
    organization_id, workspace_id, _ = auth.workspace_scope()
    state = get_state(request)
    root = Path(state.settings.code_examples_dir) / SAMPLE_DIRECTORY
    corpus = sorted((root / "corpus").glob("*.md"))
    dataset_file = root / "dataset.jsonl"
    if not corpus or not dataset_file.is_file():
        raise ProblemError(
            503, "sample_unavailable", "The bundled benchmark is not available in this deployment."
        )
    kb = await session.scalar(
        select(KnowledgeBase).where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.workspace_id == workspace_id,
            KnowledgeBase.name == SAMPLE_KNOWLEDGE_BASE,
            KnowledgeBase.deleted_at.is_(None),
        )
    )
    kb_created = kb is None
    if kb is None:
        kb = await add_knowledge_base(
            session,
            state.settings,
            auth,
            KnowledgeBaseCreate(
                workspace_id=workspace_id,
                name=SAMPLE_KNOWLEDGE_BASE,
                description="Synthetic policies of a fictional bank (NexusAI demonstration content).",
                chunking_strategy="markdown",
            ),
        )
    kb_id, kb_name = kb.id, kb.name
    documents: list[SampleDocument] = []
    for path in corpus:
        data = await anyio.Path(path).read_bytes()
        await session.refresh(kb)  # the previous upload committed, which expired it
        uploaded = await add_document(
            request, session, kb, auth, filename=path.name, data=data, title=None
        )
        documents.append(
            SampleDocument(
                document_id=uploaded.document.id,
                filename=path.name,
                status=uploaded.version.status,
                deduplicated=uploaded.deduplicated,
            )
        )
    dataset = await session.scalar(
        select(EvaluationDataset).where(
            EvaluationDataset.organization_id == organization_id,
            EvaluationDataset.workspace_id == workspace_id,
            EvaluationDataset.name == SAMPLE_DATASET,
            EvaluationDataset.deleted_at.is_(None),
        )
    )
    dataset_created = dataset is None
    if dataset is None:
        _, items = parse_items(dataset_file.name, await anyio.Path(dataset_file).read_bytes())
        dataset = await _new_dataset(
            session,
            auth,
            name=SAMPLE_DATASET,
            description="30 labeled questions over the banking policies sample (examples/rag-benchmark).",
            source="sample",
            items=items,
            max_items=state.settings.evaluation_max_items,
            action="evaluation.dataset_created",
        )
    return SampleResult(
        knowledge_base_id=kb_id,
        knowledge_base_name=kb_name,
        knowledge_base_created=kb_created,
        documents=documents,
        dataset=_dataset_out(dataset),
        dataset_created=dataset_created,
    )


# --- Runs -------------------------------------------------------------------------------------------------


async def _progress(session: AsyncSession, run_id: uuid.UUID) -> dict[str, dict[str, int]]:
    rows = await session.execute(
        select(EvaluationResult.strategy, EvaluationResult.status, func.count())
        .where(EvaluationResult.run_id == run_id)
        .group_by(EvaluationResult.strategy, EvaluationResult.status)
    )
    progress: dict[str, dict[str, int]] = {}
    for strategy, status, count in rows:
        progress.setdefault(strategy, {})[status] = int(count)
    return progress


async def _run_payload(session: AsyncSession, run: EvaluationRun) -> dict[str, Any]:
    dataset_name = await session.scalar(
        select(EvaluationDataset.name).where(EvaluationDataset.id == run.dataset_id)
    )
    return run_out(run, dataset_name or "", await _progress(session, run.id))


async def _run_out(session: AsyncSession, run: EvaluationRun) -> RunOut:
    return RunOut.model_validate(await _run_payload(session, run))


def _needs_model(config: dict[str, Any], strategies: Sequence[str]) -> bool:
    return (
        config["mode"] == "generative"
        or bool(config.get("judge_model"))
        or any(STRATEGIES[key].uses_model for key in strategies)
    )


async def _delegate(
    request: Request, run: EvaluationRun, strategies: Sequence[str]
) -> tuple[str, datetime]:
    state = get_state(request)
    if state.delegations is None:
        raise ProblemError(
            503, "evaluation_unavailable", "Evaluation runs are not available in this deployment."
        )
    scopes = [QUERY_SCOPE, *([MODEL_SCOPE] if _needs_model(run.config, strategies) else [])]
    delegation = await state.delegations.delegate(
        extract_credential(request),
        workspace_id=run.workspace_id,
        scopes=scopes,
        ttl_seconds=DELEGATION_TTL_SECONDS,
        reference=f"evaluation_run:{run.id}",
    )
    sealed = SecretBox(state.settings.encryption_key_bytes).encrypt(delegation.token, run_id=run.id)
    return sealed, delegation.expires_at


async def _enqueue(request: Request, run_id: uuid.UUID) -> None:
    try:
        await anyio.to_thread.run_sync(
            get_state(request).jobs.evaluate, run_id, get_request_context().correlation_id
        )
    except Exception as exc:  # noqa: BLE001 - the run stays queued and is picked up by the sweeper
        logger.warning("evaluation_enqueue_failed", run_id=str(run_id), error=type(exc).__name__)


@router.post("/runs", response_model=RunOut, status_code=202)
async def create_run(request: Request, session: Session, body: RunCreate) -> RunOut:
    auth = await authorize(
        request, MANAGE_EVALUATIONS, workspace_id=body.workspace_id, feature="evaluations"
    )
    _require(auth, QUERY)
    organization_id, workspace_id, _ = auth.workspace_scope()
    dataset = await session.get(EvaluationDataset, body.dataset_id)
    if (
        dataset is None
        or dataset.deleted_at is not None
        or dataset.workspace_id != workspace_id
        or dataset.organization_id != organization_id
    ):
        raise not_found("Dataset not found.")
    if dataset.item_count == 0:
        raise ProblemError(400, "empty_dataset", "The dataset has no items.")
    knowledge_bases = await load_knowledge_bases(
        session, organization_id, workspace_id, body.knowledge_base_ids
    )
    strategies = list(dict.fromkeys(body.strategies))
    references = (
        await session.scalars(
            select(EvaluationItem.relevant_documents).where(EvaluationItem.dataset_id == dataset.id)
        )
    ).all()
    resolution = await resolve_references(
        session, knowledge_bases, [reference for refs in references for reference in refs]
    )
    config: dict[str, Any] = {
        "top_k": body.top_k,
        "score_threshold": body.score_threshold,
        "rerank": body.rerank,
        "candidates": body.candidates,
        "query_variants": body.query_variants,
        "mode": body.mode,
        "model": body.model,
        "judge_model": body.judge_model,
        "max_tokens": body.max_tokens,
        "reasoning_effort": body.reasoning_effort,
        "embedding_simulated": any(
            kb.embedding_backend == "deterministic" for kb in knowledge_bases
        ),
        "resolution": resolution,
    }
    run = EvaluationRun(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        dataset_id=dataset.id,
        name=(body.name or "").strip() or f"{dataset.name} · {datetime.now(UTC):%Y-%m-%d %H:%M}",
        status="queued",
        knowledge_base_ids=[str(kb.id) for kb in knowledge_bases],
        strategies=strategies,
        config=config,
        total=dataset.item_count * len(strategies),
        completed=0,
        failed=0,
        warnings=resolution_warnings(resolution),
        created_by=auth.user_id,
    )
    run.delegation, run.delegation_expires_at = await _delegate(request, run, strategies)
    session.add(run)
    audit(
        session,
        auth=auth,
        action="evaluation.run_created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="evaluation_run",
        resource_id=run.id,
        metadata={
            "dataset_id": str(dataset.id),
            "strategies": strategies,
            "knowledge_base_ids": run.knowledge_base_ids,
            "mode": body.mode,
            "judge_model": body.judge_model,
        },
    )
    await session.commit()
    await session.refresh(run)
    await _enqueue(request, run.id)
    await session.refresh(run)
    return await _run_out(session, run)


@router.get("/runs", response_model=RunPage)
async def list_runs(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    dataset_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> RunPage:
    auth = await authorize(
        request, READ_EVALUATIONS, workspace_id=workspace_id, feature="evaluations"
    )
    organization_id, workspace, _ = auth.workspace_scope()
    query = select(EvaluationRun).where(
        EvaluationRun.organization_id == organization_id,
        EvaluationRun.workspace_id == workspace,
        EvaluationRun.deleted_at.is_(None),
    )
    if dataset_id is not None:
        query = query.where(EvaluationRun.dataset_id == dataset_id)
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = list(
        (
            await session.scalars(
                query.order_by(EvaluationRun.created_at.desc(), EvaluationRun.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
    )
    return RunPage(count=count, results=[await _run_out(session, row) for row in rows])


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(request: Request, session: Session, run_id: uuid.UUID) -> RunOut:
    run, _ = await _run_for(request, session, run_id, READ_EVALUATIONS)
    return await _run_out(session, run)


@router.get("/runs/{run_id}/results", response_model=ResultPage)
async def list_results(
    request: Request,
    session: Session,
    run_id: uuid.UUID,
    strategy: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ResultPage:
    run, _ = await _run_for(request, session, run_id, READ_EVALUATIONS)
    query = select(EvaluationResult).where(EvaluationResult.run_id == run.id)
    if strategy is not None:
        query = query.where(EvaluationResult.strategy == strategy)
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.scalars(
        query.order_by(EvaluationResult.position, EvaluationResult.strategy)
        .limit(limit)
        .offset(offset)
    )
    return ResultPage(
        count=count, results=[ResultOut.model_validate(result_out(row)) for row in rows]
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(request: Request, session: Session, run_id: uuid.UUID) -> RunOut:
    run, auth = await _run_for(request, session, run_id, MANAGE_EVALUATIONS)
    if run.status not in {"queued", "running"}:
        raise ProblemError(409, "run_finished", f"The run is already {run.status}.")
    now = datetime.now(UTC)
    run.cancel_requested_at = run.cancel_requested_at or now
    if run.status == "queued":
        # No worker holds it: cancel now (a worker that picks it up later skips it).
        run.status = "cancelled"
        run.finished_at = now
        run.delegation = None
        run.delegation_expires_at = None
        audit(
            session,
            auth=auth,
            action="evaluation.run_cancelled",
            organization_id=run.organization_id,
            workspace_id=run.workspace_id,
            resource_type="evaluation_run",
            resource_id=run.id,
            metadata={"results": run.completed, "errors": run.failed, "total": run.total},
        )
    await session.commit()
    await session.refresh(run)
    return await _run_out(session, run)


@router.post("/runs/{run_id}/resume", response_model=RunOut)
async def resume_run(request: Request, session: Session, run_id: uuid.UUID) -> RunOut:
    run, auth = await _run_for(request, session, run_id, MANAGE_EVALUATIONS)
    _require(auth, QUERY)
    if run.status not in {"failed", "cancelled"}:
        raise ProblemError(409, "run_not_resumable", f"A {run.status} run cannot be resumed.")
    if run.created_by != auth.user_id:
        raise ProblemError(
            403, "not_run_requester", "Only the person who started the run can resume it."
        )
    run.delegation, run.delegation_expires_at = await _delegate(request, run, list(run.strategies))
    run.status = "queued"
    run.cancel_requested_at = None
    run.error_code = None
    run.error_message = None
    run.finished_at = None
    run.heartbeat_at = None
    audit(
        session,
        auth=auth,
        action="evaluation.run_resumed",
        organization_id=run.organization_id,
        workspace_id=run.workspace_id,
        resource_type="evaluation_run",
        resource_id=run.id,
        metadata={"results": run.completed, "errors": run.failed, "total": run.total},
    )
    await session.commit()
    await _enqueue(request, run.id)
    await session.refresh(run)
    return await _run_out(session, run)


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(request: Request, session: Session, run_id: uuid.UUID) -> Response:
    run, auth = await _run_for(request, session, run_id, MANAGE_EVALUATIONS)
    now = datetime.now(UTC)
    await session.execute(
        update(EvaluationRun)
        .where(EvaluationRun.id == run.id)
        .values(
            deleted_at=now,
            cancel_requested_at=func.coalesce(EvaluationRun.cancel_requested_at, now),
            delegation=None,
            delegation_expires_at=None,
        )
    )
    audit(
        session,
        auth=auth,
        action="evaluation.run_deleted",
        organization_id=run.organization_id,
        workspace_id=run.workspace_id,
        resource_type="evaluation_run",
        resource_id=run.id,
        metadata={"name": run.name, "status": run.status},
    )
    await session.commit()
    return Response(status_code=204)


@router.get(
    "/runs/{run_id}/export",
    responses={
        200: {
            "content": {"application/json": {}, "text/csv": {}},
            "description": "The run, its dataset items, metric definitions, summary, and every result.",
        }
    },
)
async def export_run(
    request: Request,
    session: Session,
    run_id: uuid.UUID,
    format: Literal["json", "csv"] = "json",
) -> Response:
    run, _ = await _run_for(request, session, run_id, READ_EVALUATIONS)
    rows = (
        await session.scalars(
            select(EvaluationResult)
            .where(EvaluationResult.run_id == run.id)
            .order_by(EvaluationResult.position, EvaluationResult.strategy)
        )
    ).all()
    # Serialized exactly as the API returns them, so an export reproduces the displayed results.
    results = [ResultOut.model_validate(result_out(row)).model_dump(mode="json") for row in rows]
    filename = f"evaluation-run-{run.id}"
    if format == "csv":
        return Response(
            csv_export(results),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )
    dataset = await session.get(EvaluationDataset, run.dataset_id)
    items = (
        await session.scalars(
            select(EvaluationItem)
            .where(EvaluationItem.dataset_id == run.dataset_id)
            .order_by(EvaluationItem.position)
        )
    ).all()
    payload = RunOut.model_validate(await _run_payload(session, run)).model_dump(mode="json")
    body = json_export(
        payload,
        {
            "id": str(run.dataset_id),
            "name": dataset.name if dataset is not None else "",
            "resolution": dict(run.config.get("resolution") or {}),
        },
        [ItemOut.model_validate(item_out(item)).model_dump(mode="json") for item in items],
        results,
    )
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}.json"'},
    )
