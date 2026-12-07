"""Rebuild the derived lexical and graph indexes from PostgreSQL (ADR-0034).

Used by `nexus-knowledge rebuild-lexical` and `rebuild-graph`, for example after enabling the enterprise profile on
a deployment with existing documents, or after losing an index volume. Only current versions of active documents
and repositories are indexed; superseded ones are removed.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from nexus_knowledge.code.indexing import project_version
from nexus_knowledge.config import Settings
from nexus_knowledge.entities import extract_document_entities
from nexus_knowledge.graph_store import GraphChunk, GraphStore, build_graph_store
from nexus_knowledge.lexical import LexicalChunk, LexicalIndex, build_lexical_index
from nexus_knowledge.models import (
    Chunk,
    Document,
    KnowledgeBase,
    Repository,
    RepositoryVersion,
)
from nexus_knowledge.vectors import TenantScope

logger = structlog.get_logger(__name__)


class RebuildError(RuntimeError):
    pass


def _documents(
    sessions: sessionmaker[Session], knowledge_base_id: uuid.UUID | None
) -> list[tuple[Document, KnowledgeBase]]:
    with sessions() as session:
        query = (
            select(Document, KnowledgeBase)
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .where(
                Document.deleted_at.is_(None),
                KnowledgeBase.deleted_at.is_(None),
                Document.current_version_id.is_not(None),
            )
            .order_by(Document.id)
        )
        if knowledge_base_id is not None:
            query = query.where(KnowledgeBase.id == knowledge_base_id)
        return [(document, kb) for document, kb in session.execute(query).all()]


def _chunks(sessions: sessionmaker[Session], version_id: uuid.UUID) -> list[Chunk]:
    with sessions() as session:
        return list(
            session.execute(
                select(Chunk)
                .where(Chunk.version_id == version_id, Chunk.kind != "parent")
                .order_by(Chunk.chunk_index)
            ).scalars()
        )


def rebuild_lexical(
    settings: Settings, sessions: sessionmaker[Session], knowledge_base_id: uuid.UUID | None = None
) -> int:
    index: LexicalIndex | None = build_lexical_index(settings)
    if index is None:
        raise RebuildError("NEXUS_KNOWLEDGE_LEXICAL_URL is not set.")
    total = 0
    for document, kb in _documents(sessions, knowledge_base_id):
        if document.current_version_id is None:  # filtered by the query; kept for type narrowing
            continue
        scope = TenantScope(document.organization_id, document.workspace_id)
        chunks = _chunks(sessions, document.current_version_id)
        index.delete_document(scope, document.id)
        index.index_chunks(
            scope,
            knowledge_base_id=kb.id,
            document_id=document.id,
            version_id=document.current_version_id,
            chunks=[LexicalChunk(chunk.id, chunk.text, chunk.section) for chunk in chunks],
        )
        total += len(chunks)
    logger.info("lexical_index_rebuilt", chunks=total)
    return total


def rebuild_graph(
    settings: Settings,
    sessions: sessionmaker[Session],
    *,
    knowledge_base_id: uuid.UUID | None = None,
    repository_id: uuid.UUID | None = None,
) -> dict[str, int]:
    graph: GraphStore | None = build_graph_store(settings)
    if graph is None:
        raise RebuildError("NEXUS_KNOWLEDGE_GRAPH_URL is not set.")
    counts = {"documents": 0, "repositories": 0}
    try:
        if repository_id is None:
            for document, kb in _documents(sessions, knowledge_base_id):
                if document.current_version_id is None:  # filtered by the query
                    continue
                scope = TenantScope(document.organization_id, document.workspace_id)
                chunks = _chunks(sessions, document.current_version_id)
                entities = extract_document_entities([chunk.text for chunk in chunks])
                graph.delete_document(scope, kb.id, document.id)
                graph.write_version(
                    scope,
                    knowledge_base_id=kb.id,
                    document_id=document.id,
                    version_id=document.current_version_id,
                    chunks=[
                        GraphChunk(chunk.id, found)
                        for chunk, found in zip(chunks, entities, strict=True)
                    ],
                )
                counts["documents"] += 1
        if knowledge_base_id is None:
            with sessions() as session:
                query = (
                    select(Repository, RepositoryVersion)
                    .join(RepositoryVersion, RepositoryVersion.id == Repository.current_version_id)
                    .where(Repository.deleted_at.is_(None))
                    .order_by(Repository.id)
                )
                if repository_id is not None:
                    query = query.where(Repository.id == repository_id)
                rows = session.execute(query).all()
            for repository, version in rows:
                project_version(
                    sessions, graph, repository, version.deduplicated_from_id or version.id
                )
                counts["repositories"] += 1
    finally:
        graph.close()
    logger.info("graph_index_rebuilt", **counts)
    return counts
