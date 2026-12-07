"""Asynchronous ingestion pipeline (RAG-002, RAG-003, ADR-0018), run by the Celery worker.

`ingest_version` claims a version with one conditional UPDATE, so duplicate deliveries of the same job
(at-least-once queues) process it once. Chunk IDs are derived from the version ID and chunk index, so a
retried run overwrites its own vectors instead of duplicating them. Permanent problems (unsupported or
damaged files) fail the version with a user-facing code; transient ones (object store, Qdrant, embedding
model) return it to the queue until the attempt budget is spent. A failed version can be retried manually.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import structlog
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from nexus_knowledge.chunking import ChunkDraft, ChunkingConfig, chunk_document, embedding_input
from nexus_knowledge.config import Settings
from nexus_knowledge.embeddings import EmbeddingError, get_embedder
from nexus_knowledge.entities import extract_document_entities
from nexus_knowledge.extraction import ExtractionError, extract
from nexus_knowledge.graph_store import GraphChunk, GraphIndexError, GraphStore
from nexus_knowledge.lexical import LexicalChunk, LexicalIndex, LexicalIndexError
from nexus_knowledge.models import Chunk, Document, DocumentVersion, KnowledgeBase, OutboxEvent
from nexus_knowledge.storage import ObjectStore, ObjectStoreError, document_prefix
from nexus_knowledge.vectors import TenantScope, VectorIndex, VectorIndexError, VectorPoint
from nexus_service.outbox import enqueue_audit_event, system_actor

logger = structlog.get_logger("nexus.ingestion")
WORKER_ACTOR = system_actor("knowledge-worker")
MAX_ATTEMPTS = 5
_EMBED_BATCH = 64
_CHUNK_NAMESPACE = uuid.UUID("6f6b2f3e-6b2c-4c47-9a3e-2c7d9c2f1a10")
_TRANSIENT = (
    ObjectStoreError,
    VectorIndexError,
    EmbeddingError,
    LexicalIndexError,
    GraphIndexError,
)

Outcome = Literal["ready", "failed", "skipped", "retry"]


class RetryableIngestionError(RuntimeError):
    """Raised to the queue so the job is delivered again later."""


@dataclass(slots=True)
class IngestionDeps:
    settings: Settings
    sessions: sessionmaker[Session]
    store: ObjectStore
    index: VectorIndex
    # Derived indexes of the enterprise profile (ADR-0034); None when not configured.
    lexical: LexicalIndex | None = None
    graph: GraphStore | None = None


def chunk_id(version_id: uuid.UUID, index: int) -> uuid.UUID:
    return uuid.uuid5(_CHUNK_NAMESPACE, f"{version_id}:{index}")


def _claim(session: Session, version_id: uuid.UUID, stale_seconds: int) -> bool:
    claimed = session.execute(
        text(
            "UPDATE document_versions SET status = 'processing', stage = 'extracting', progress = 5, "
            "attempts = attempts + 1, processing_started_at = now(), error_code = NULL, "
            "error_message = NULL, updated_at = now() "
            "WHERE id = :id AND (status = 'pending' OR (status = 'processing' AND "
            "processing_started_at < now() - make_interval(secs => :stale))) RETURNING id"
        ),
        {"id": version_id, "stale": stale_seconds},
    ).first()
    return claimed is not None


def _progress(deps: IngestionDeps, version_id: uuid.UUID, stage: str, progress: int) -> None:
    with deps.sessions() as session, session.begin():
        session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version_id, DocumentVersion.status == "processing")
            .values(stage=stage, progress=progress)
        )


def _fail(deps: IngestionDeps, version: DocumentVersion, code: str, message: str) -> None:
    with deps.sessions() as session, session.begin():
        session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version.id)
            .values(
                status="failed",
                stage="failed",
                error_code=code,
                error_message=message[:500],
                completed_at=datetime.now(UTC),
            )
        )
        enqueue_audit_event(
            session,
            OutboxEvent,
            actor=WORKER_ACTOR,
            action="document.ingestion_failed",
            outcome="failure",
            organization_id=version.organization_id,
            workspace_id=version.workspace_id,
            resource_type="document",
            resource_id=version.document_id,
            metadata={"version": version.version_number, "error_code": code},
        )
    logger.warning("ingestion_failed", version_id=str(version.id), error_code=code)


def _requeue(deps: IngestionDeps, version: DocumentVersion, error: Exception) -> Outcome:
    if version.attempts >= MAX_ATTEMPTS:
        _fail(
            deps,
            version,
            "temporary_failure",
            f"Ingestion failed {version.attempts} times because a dependency was unavailable: {error}",
        )
        return "failed"
    with deps.sessions() as session, session.begin():
        session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version.id)
            .values(
                status="pending",
                stage="queued",
                progress=0,
                error_code="retrying",
                error_message=f"Waiting to retry: {error}"[:500],
            )
        )
    logger.warning(
        "ingestion_retry", version_id=str(version.id), attempts=version.attempts, error=str(error)
    )
    return "retry"


def ingest_version(deps: IngestionDeps, version_id: uuid.UUID) -> Outcome:
    with deps.sessions() as session, session.begin():
        if not _claim(session, version_id, deps.settings.stale_ingestion_seconds):
            return "skipped"
        row = session.execute(
            select(DocumentVersion, KnowledgeBase)
            .join(KnowledgeBase, KnowledgeBase.id == DocumentVersion.knowledge_base_id)
            .where(DocumentVersion.id == version_id)
        ).one()
        version, kb = row
    try:
        return _run(deps, version, kb)
    except ExtractionError as exc:
        _fail(deps, version, exc.code, exc.message)
        return "failed"
    except _TRANSIENT as exc:
        return _requeue(deps, version, exc)
    except Exception as exc:
        logger.error("ingestion_crashed", version_id=str(version.id), exc_info=exc)
        _fail(deps, version, "internal_error", "Ingestion failed unexpectedly; it can be retried.")
        return "failed"


def _run(deps: IngestionDeps, version: DocumentVersion, kb: KnowledgeBase) -> Outcome:
    settings = deps.settings
    scope = TenantScope(version.organization_id, version.workspace_id)
    data = deps.store.get(version.object_key)
    if hashlib.sha256(data).hexdigest() != version.content_hash:
        raise ExtractionError(
            "integrity_error", "The stored file does not match its recorded checksum."
        )
    extracted = extract(
        version.media_type,
        data,
        max_pages=settings.max_pdf_pages,
        max_characters=settings.max_extracted_characters,
    )

    _progress(deps, version.id, "chunking", 25)
    embedder = get_embedder(settings, kb.embedding_backend, kb.embedding_model)
    if embedder.dimension != kb.embedding_dimension:
        raise EmbeddingError(
            f"The embedding model now returns {embedder.dimension} dimensions; the knowledge base uses "
            f"{kb.embedding_dimension}."
        )
    drafts = chunk_document(
        extracted,
        ChunkingConfig(
            kb.chunking_strategy, kb.chunk_size, kb.chunk_overlap, parent_size=kb.parent_chunk_size
        ),
        embedder.tokenizer,
        media_type=version.media_type,
    )
    # Parent chunks (parent-child strategy) are returned as context but never embedded or searched.
    searchable = [index for index, draft in enumerate(drafts) if draft.kind != "parent"]
    if not searchable:
        raise ExtractionError("no_text", "No text remained after chunking.")

    _progress(deps, version.id, "embedding", 35)
    vectors: list[list[float]] = []
    for start in range(0, len(searchable), _EMBED_BATCH):
        batch = [drafts[index] for index in searchable[start : start + _EMBED_BATCH]]
        vectors.extend(
            embedder.embed_documents([embedding_input(d.text, d.section) for d in batch])
        )
        _progress(
            deps, version.id, "embedding", 35 + int(50 * (start + len(batch)) / len(searchable))
        )

    _progress(deps, version.id, "indexing", 88)
    deps.index.ensure_collection(kb.collection, kb.embedding_dimension)
    deps.index.delete_version(
        kb.collection, scope, version.id
    )  # remove vectors of an interrupted run
    deps.index.upsert(
        kb.collection,
        scope,
        [
            VectorPoint(
                chunk_id=chunk_id(version.id, index),
                vector=vector,
                knowledge_base_id=kb.id,
                document_id=version.document_id,
                version_id=version.id,
                chunk_index=index,
            )
            for index, vector in zip(searchable, vectors, strict=True)
        ],
    )
    _write_derived_indexes(deps, version, kb, drafts, searchable)

    superseded: uuid.UUID | None = None
    with deps.sessions() as session, session.begin():
        document = session.execute(
            select(Document).where(Document.id == version.document_id).with_for_update()
        ).scalar_one()
        session.execute(delete(Chunk).where(Chunk.version_id == version.id))
        session.add_all(
            Chunk(
                id=chunk_id(version.id, index),
                organization_id=version.organization_id,
                workspace_id=version.workspace_id,
                knowledge_base_id=kb.id,
                document_id=version.document_id,
                version_id=version.id,
                chunk_index=index,
                text=draft.text,
                section=draft.section,
                page=draft.page,
                start_offset=draft.start,
                end_offset=draft.end,
                token_count=draft.token_count,
                kind=draft.kind,
                parent_id=chunk_id(version.id, draft.parent) if draft.parent is not None else None,
            )
            for index, draft in enumerate(drafts)
        )
        session.execute(
            update(DocumentVersion)
            .where(DocumentVersion.id == version.id)
            .values(
                status="ready",
                stage="ready",
                progress=100,
                chunk_count=len(searchable),
                character_count=extracted.character_count,
                page_count=extracted.page_count,
                error_code=None,
                error_message=None,
                completed_at=datetime.now(UTC),
            )
        )
        current_number = None
        if document.current_version_id is not None:
            current_number = session.execute(
                select(DocumentVersion.version_number).where(
                    DocumentVersion.id == document.current_version_id
                )
            ).scalar_one_or_none()
        if document.deleted_at is None and (
            current_number is None or version.version_number > current_number
        ):
            superseded = document.current_version_id
            document.current_version_id = version.id
        enqueue_audit_event(
            session,
            OutboxEvent,
            actor=WORKER_ACTOR,
            action="document.ingested",
            organization_id=version.organization_id,
            workspace_id=version.workspace_id,
            resource_type="document",
            resource_id=version.document_id,
            metadata={
                "version": version.version_number,
                "chunks": len(searchable),
                "embedding_model": kb.embedding_model,
            },
        )
    if superseded is not None:
        # Retrieval only cites current versions, so leftover index entries are harmless; remove them anyway.
        try:
            deps.index.delete_version(kb.collection, scope, superseded)
            if deps.lexical is not None:
                deps.lexical.delete_version(scope, superseded)
            if deps.graph is not None:
                deps.graph.delete_version(scope, kb.id, superseded)
        except (VectorIndexError, LexicalIndexError, GraphIndexError) as exc:
            logger.warning(
                "superseded_index_entries_not_deleted", version_id=str(superseded), error=str(exc)
            )
    logger.info("ingestion_ready", version_id=str(version.id), chunks=len(searchable))
    return "ready"


def _write_derived_indexes(
    deps: IngestionDeps,
    version: DocumentVersion,
    kb: KnowledgeBase,
    drafts: list[ChunkDraft],
    searchable: list[int],
) -> None:
    """Index the searchable chunks in Elasticsearch and their entities in Neo4j when configured (ADR-0034)."""
    scope = TenantScope(version.organization_id, version.workspace_id)
    if deps.lexical is not None:
        deps.lexical.index_chunks(
            scope,
            knowledge_base_id=kb.id,
            document_id=version.document_id,
            version_id=version.id,
            chunks=[
                LexicalChunk(chunk_id(version.id, index), drafts[index].text, drafts[index].section)
                for index in searchable
            ],
        )
    if deps.graph is not None:
        entities = extract_document_entities([drafts[index].text for index in searchable])
        deps.graph.write_version(
            scope,
            knowledge_base_id=kb.id,
            document_id=version.document_id,
            version_id=version.id,
            chunks=[
                GraphChunk(chunk_id(version.id, index), found)
                for index, found in zip(searchable, entities, strict=True)
            ],
        )


def purge_document(deps: IngestionDeps, document_id: uuid.UUID) -> bool:
    """Remove a deleted document's vectors and stored files, then its rows. Safe to repeat."""
    with deps.sessions() as session:
        row = session.execute(
            select(Document, KnowledgeBase)
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .where(Document.id == document_id)
        ).first()
    if row is None:
        return False
    document, kb = row
    if document.deleted_at is None:
        return False
    scope = TenantScope(document.organization_id, document.workspace_id)
    deps.index.delete_document(kb.collection, scope, document.id)
    if deps.lexical is not None:
        deps.lexical.delete_document(scope, document.id)
    if deps.graph is not None:
        deps.graph.delete_document(scope, kb.id, document.id)
    deps.store.delete_prefix(
        document_prefix(document.organization_id, document.workspace_id, kb.id, document.id)
    )
    with deps.sessions() as session, session.begin():
        session.execute(delete(Document).where(Document.id == document.id))
    return True


def purge_knowledge_base(deps: IngestionDeps, knowledge_base_id: uuid.UUID) -> bool:
    """Remove a knowledge base's vectors, files, and rows (after the API removed it from use)."""
    with deps.sessions() as session:
        kb = session.get(KnowledgeBase, knowledge_base_id)
    if kb is None or kb.deleted_at is None:
        return False
    scope = TenantScope(kb.organization_id, kb.workspace_id)
    deps.index.delete_knowledge_base(kb.collection, scope, kb.id)
    if deps.lexical is not None:
        deps.lexical.delete_knowledge_base(scope, kb.id)
    if deps.graph is not None:
        deps.graph.delete_knowledge_base(scope, kb.id)
    deps.store.delete_prefix(f"org/{kb.organization_id}/ws/{kb.workspace_id}/kb/{kb.id}/")
    with deps.sessions() as session, session.begin():
        session.execute(delete(KnowledgeBase).where(KnowledgeBase.id == kb.id))
    return True


def stale_versions(session: Session, older_than: timedelta) -> list[uuid.UUID]:
    """Pending versions whose job may have been lost, and processing versions whose worker died."""
    cutoff = datetime.now(UTC) - older_than
    rows = session.execute(
        select(DocumentVersion.id)
        .where(
            ((DocumentVersion.status == "pending") & (DocumentVersion.updated_at < cutoff))
            | (
                (DocumentVersion.status == "processing")
                & (DocumentVersion.processing_started_at < cutoff)
            )
        )
        .limit(100)
    )
    return list(rows.scalars())


Enqueue = Callable[[uuid.UUID], None]
