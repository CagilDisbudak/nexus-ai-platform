"""Dense search and passage resolution shared by every strategy.

`dense_search` embeds the query once per embedding model and searches Qdrant within the caller's tenant scope,
using each knowledge base's own similarity threshold (or the request's). `resolve` turns ranked chunk IDs from any
index into passages after re-checking each chunk in PostgreSQL: it must belong to the scope and a selected
knowledge base, its document must not be deleted, and it must come from the document's current version. Child
chunks (parent-child chunking) resolve to their parent, which is the passage the model sees; several children of
one parent collapse into one passage that keeps the best rank.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Mapping

import anyio
from sqlalchemy import select

from nexus_knowledge.answering import Passage
from nexus_knowledge.embeddings import get_embedder
from nexus_knowledge.models import Chunk, Document, DocumentVersion, KnowledgeBase
from nexus_knowledge.retrieval.base import Ranked, RetrievalContext
from nexus_knowledge.retrieval.fusion import max_merge


async def dense_search(
    ctx: RetrievalContext, query: str, *, limit: int, threshold: float | None
) -> Ranked:
    groups: dict[tuple[str, str, str, float], list[KnowledgeBase]] = {}
    for kb in ctx.knowledge_bases:
        effective = threshold if threshold is not None else kb.score_threshold
        groups.setdefault(
            (kb.embedding_backend, kb.embedding_model, kb.collection, effective), []
        ).append(kb)
    vectors: dict[tuple[str, str], list[float]] = {}
    lists: list[Ranked] = []
    for (backend, model, collection, effective), kbs in groups.items():
        if (backend, model) not in vectors:
            embedder = get_embedder(ctx.settings, backend, model)
            vectors[(backend, model)] = await anyio.to_thread.run_sync(embedder.embed_query, query)
        search = functools.partial(
            ctx.index.search,
            collection,
            ctx.scope,
            knowledge_base_ids=[kb.id for kb in kbs],
            vector=vectors[(backend, model)],
            limit=limit,
            score_threshold=effective,
        )
        hits = await anyio.to_thread.run_sync(search)
        lists.append([(hit.chunk_id, max(hit.score, 0.0)) for hit in hits])
    return max_merge(lists)[:limit]


async def resolve(
    ctx: RetrievalContext,
    ranked: Ranked,
    limit: int,
    *,
    details: Mapping[uuid.UUID, dict[str, float]] | None = None,
) -> list[Passage]:
    """Passages for the best `limit` distinct chunks (parents for child chunks), numbered from 1."""
    if not ranked or limit <= 0:
        return []
    scope = ctx.scope
    rows = await ctx.session.execute(
        select(Chunk, Document.title, DocumentVersion.version_number, DocumentVersion.filename)
        .join(Document, Document.id == Chunk.document_id)
        .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
        .where(
            Chunk.id.in_([chunk_id for chunk_id, _ in ranked]),
            Chunk.organization_id == scope.organization_id,
            Chunk.workspace_id == scope.workspace_id,
            Chunk.knowledge_base_id.in_([kb.id for kb in ctx.knowledge_bases]),
            Chunk.kind != "parent",
            Document.deleted_at.is_(None),
            Document.current_version_id == Chunk.version_id,
        )
    )
    found = {row[0].id: (row[0], row[1], row[2], row[3]) for row in rows}
    parent_ids = {row[0].parent_id for row in found.values() if row[0].parent_id is not None}
    parents: dict[uuid.UUID, Chunk] = {}
    if parent_ids:
        parents = {
            chunk.id: chunk
            for chunk in await ctx.session.scalars(
                select(Chunk).where(
                    Chunk.id.in_(parent_ids),
                    Chunk.organization_id == scope.organization_id,
                    Chunk.workspace_id == scope.workspace_id,
                    Chunk.kind == "parent",
                )
            )
        }
    passages: list[Passage] = []
    seen: set[uuid.UUID] = set()
    for chunk_id, score in ranked:
        row = found.get(chunk_id)
        if row is None:
            continue
        chunk, title, version_number, filename = row
        matched: str | None = None
        if chunk.parent_id is not None:
            parent = parents.get(chunk.parent_id)
            if parent is None:
                continue
            matched, chunk = chunk.text, parent
        if chunk.id in seen:
            continue
        seen.add(chunk.id)
        passages.append(
            Passage(
                number=len(passages) + 1,
                score=score,
                chunk=chunk,
                document_title=title,
                version_number=version_number,
                filename=filename,
                matched_text=matched,
                scores=dict((details or {}).get(chunk_id, {})),
            )
        )
        if len(passages) == limit:
            break
    return passages
