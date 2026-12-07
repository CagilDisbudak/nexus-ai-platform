"""Knowledge base management."""

from __future__ import annotations

import uuid
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_common.ids import uuid7
from nexus_knowledge.api.deps import (
    MANAGE,
    READ,
    audit,
    authorize,
    get_session,
    get_state,
    knowledge_base_for,
)
from nexus_knowledge.chunking import DEFAULT_PARENT_SIZE, DEFAULTS, ChunkingConfig
from nexus_knowledge.config import DEFAULT_EMBEDDING_MODEL, Settings
from nexus_knowledge.embeddings import collection_name, get_embedder
from nexus_knowledge.models import Chunk, Document, DocumentVersion, KnowledgeBase
from nexus_knowledge.schemas import (
    ChunkingOut,
    EmbeddingOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeBaseUpdate,
)
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/knowledge/bases", tags=["knowledge bases"])
Session = Annotated[AsyncSession, Depends(get_session)]


def default_threshold(backend: str, model: str) -> float:
    """Measured defaults (ADR-0020); other models start at a conservative 0.5 and can be tuned."""
    if backend == "deterministic":
        return 0.15
    if model == DEFAULT_EMBEDDING_MODEL:
        return 0.35
    return 0.5


async def kb_out(session: AsyncSession, kb: KnowledgeBase) -> KnowledgeBaseOut:
    active = (Document.knowledge_base_id == kb.id) & Document.deleted_at.is_(None)
    documents = (await session.execute(select(func.count()).where(active))).scalar_one()
    ready = (
        await session.execute(
            select(func.count()).where(active, Document.current_version_id.is_not(None))
        )
    ).scalar_one()
    chunks = (
        await session.execute(
            select(func.count(Chunk.id))
            .join(Document, Document.current_version_id == Chunk.version_id)
            .where(Chunk.knowledge_base_id == kb.id, Document.deleted_at.is_(None))
        )
    ).scalar_one()
    return KnowledgeBaseOut(
        id=kb.id,
        organization_id=kb.organization_id,
        workspace_id=kb.workspace_id,
        name=kb.name,
        description=kb.description,
        embedding=EmbeddingOut(
            backend=kb.embedding_backend,
            model=kb.embedding_model,
            dimension=kb.embedding_dimension,
            simulated=kb.embedding_backend == "deterministic",
        ),
        chunking=ChunkingOut(
            strategy=kb.chunking_strategy,  # type: ignore[arg-type]
            size=kb.chunk_size,
            overlap=kb.chunk_overlap,
            unit="tokens" if kb.chunking_strategy == "token" else "characters",
            parent_size=kb.parent_chunk_size,
        ),
        score_threshold=kb.score_threshold,
        document_count=documents,
        ready_document_count=ready,
        chunk_count=chunks,
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.get("", response_model=list[KnowledgeBaseOut])
async def list_knowledge_bases(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[KnowledgeBaseOut]:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    organization_id, _, _ = auth.workspace_scope()
    rows = await session.execute(
        select(KnowledgeBase)
        .where(
            KnowledgeBase.organization_id == organization_id,
            KnowledgeBase.workspace_id == workspace_id,
            KnowledgeBase.deleted_at.is_(None),
        )
        .order_by(KnowledgeBase.name)
    )
    return [await kb_out(session, kb) for kb in rows.scalars()]


@router.post("", response_model=KnowledgeBaseOut, status_code=201)
async def create_knowledge_base(
    request: Request, session: Session, body: KnowledgeBaseCreate
) -> KnowledgeBaseOut:
    auth = await authorize(request, MANAGE, workspace_id=body.workspace_id)
    kb = await add_knowledge_base(session, get_state(request).settings, auth, body)
    return await kb_out(session, kb)


async def add_knowledge_base(
    session: AsyncSession, settings: Settings, auth: AuthContext, body: KnowledgeBaseCreate
) -> KnowledgeBase:
    """Validate, create, and audit a knowledge base in the caller's workspace (also used by samples)."""
    organization_id, workspace_id, _ = auth.workspace_scope()
    default_size, default_overlap = DEFAULTS[body.chunking_strategy]
    chunking = ChunkingConfig(
        body.chunking_strategy,
        body.chunk_size if body.chunk_size is not None else default_size,
        body.chunk_overlap if body.chunk_overlap is not None else default_overlap,
        parent_size=(
            body.parent_chunk_size or DEFAULT_PARENT_SIZE
            if body.chunking_strategy == "parent_child"
            else body.parent_chunk_size
        ),
    )
    try:
        chunking.validate()
    except ValueError as exc:
        raise ProblemError(
            400,
            "validation_error",
            str(exc),
            errors=[{"field": "chunk_size", "code": "invalid", "message": str(exc)}],
        ) from exc
    embedder = get_embedder(settings)
    kb = KnowledgeBase(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        name=body.name,
        description=body.description.strip(),
        embedding_backend=embedder.backend,
        embedding_model=embedder.model,
        embedding_dimension=embedder.dimension,
        collection=collection_name(embedder.backend, embedder.model, embedder.dimension),
        chunking_strategy=chunking.strategy,
        chunk_size=chunking.size,
        chunk_overlap=chunking.overlap,
        parent_chunk_size=chunking.parent_size,
        score_threshold=(
            body.score_threshold
            if body.score_threshold is not None
            else default_threshold(embedder.backend, embedder.model)
        ),
        created_by=auth.user_id,
    )
    session.add(kb)
    audit(
        session,
        auth=auth,
        action="knowledge_base.created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="knowledge_base",
        resource_id=kb.id,
        metadata={
            "name": kb.name,
            "embedding_model": kb.embedding_model,
            "chunking_strategy": kb.chunking_strategy,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", f"A knowledge base named {body.name!r} already exists here."
        ) from exc
    await session.refresh(kb)
    return kb


@router.get("/{knowledge_base_id}", response_model=KnowledgeBaseOut)
async def get_knowledge_base(
    request: Request, session: Session, knowledge_base_id: uuid.UUID
) -> KnowledgeBaseOut:
    kb, _ = await knowledge_base_for(request, session, knowledge_base_id, READ)
    return await kb_out(session, kb)


@router.patch("/{knowledge_base_id}", response_model=KnowledgeBaseOut)
async def update_knowledge_base(
    request: Request, session: Session, knowledge_base_id: uuid.UUID, body: KnowledgeBaseUpdate
) -> KnowledgeBaseOut:
    kb, auth = await knowledge_base_for(request, session, knowledge_base_id, MANAGE)
    changes = {}
    for field, raw in body.changes().items():
        value = raw.strip() if field == "description" else raw
        if getattr(kb, field) != value:
            changes[field] = {"from": getattr(kb, field), "to": value}
            setattr(kb, field, value)
    if changes:
        audit(
            session,
            auth=auth,
            action="knowledge_base.updated",
            organization_id=kb.organization_id,
            workspace_id=kb.workspace_id,
            resource_type="knowledge_base",
            resource_id=kb.id,
            metadata={"changes": changes},
        )
        try:
            await session.commit()
        except IntegrityError as exc:
            raise ProblemError(
                409, "conflict", "A knowledge base with this name already exists here."
            ) from exc
        await session.refresh(kb)
    return await kb_out(session, kb)


@router.delete("/{knowledge_base_id}", status_code=204)
async def delete_knowledge_base(
    request: Request, session: Session, knowledge_base_id: uuid.UUID
) -> Response:
    """Removes the knowledge base from use immediately; vectors and files are purged in the background."""
    kb, auth = await knowledge_base_for(request, session, knowledge_base_id, MANAGE)
    # Mark every document deleted first: retrieval ignores them even before the purge job runs.
    await session.execute(
        update(Document)
        .where(Document.knowledge_base_id == kb.id, Document.deleted_at.is_(None))
        .values(deleted_at=func.now())
    )
    await session.execute(
        update(DocumentVersion)
        .where(
            DocumentVersion.knowledge_base_id == kb.id,
            DocumentVersion.status.in_(("pending", "processing")),
        )
        .values(
            status="failed",
            stage="failed",
            error_code="deleted",
            error_message="The knowledge base was deleted.",
        )
    )
    kb.deleted_at = func.now()
    audit(
        session,
        auth=auth,
        action="knowledge_base.deleted",
        organization_id=kb.organization_id,
        workspace_id=kb.workspace_id,
        resource_type="knowledge_base",
        resource_id=kb.id,
        metadata={"name": kb.name},
    )
    await session.commit()
    await anyio.to_thread.run_sync(get_state(request).jobs.purge_knowledge_base, kb.id)
    return Response(status_code=204)
