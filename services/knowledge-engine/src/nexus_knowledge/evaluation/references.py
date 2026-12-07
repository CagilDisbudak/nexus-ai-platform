"""Relevant-document references of dataset items, resolved to documents when a run is created (ADR-0035).

A reference names a document of the evaluated knowledge bases by document ID, by filename (of its latest
version), or by title, tried in that order; filenames and titles match case-insensitively. Ranking metrics use
document IDs as relevance labels. A reference that matches no document stays a label as
`unresolved:<reference>` (relevant but never retrievable, so it lowers recall instead of disappearing) and is
reported as a run warning; a reference that matches several documents makes each of them relevant and is
reported as well.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.models import Document, DocumentVersion, KnowledgeBase

UNRESOLVED = "unresolved:"
_LISTED = 10


async def resolve_references(
    session: AsyncSession,
    knowledge_bases: Sequence[KnowledgeBase],
    references: Iterable[str],
) -> dict[str, list[str]]:
    """Each reference and the IDs of the active documents it names (empty when it names none)."""
    wanted = list(dict.fromkeys(references))
    if not wanted or not knowledge_bases:
        return {reference: [] for reference in wanted}
    organization_id = knowledge_bases[0].organization_id
    workspace_id = knowledge_bases[0].workspace_id
    rows = await session.execute(
        select(Document.id, Document.title, DocumentVersion.filename)
        .outerjoin(
            DocumentVersion,
            (DocumentVersion.document_id == Document.id)
            & (DocumentVersion.version_number == Document.latest_version_number),
        )
        .where(
            Document.organization_id == organization_id,
            Document.workspace_id == workspace_id,
            Document.knowledge_base_id.in_([kb.id for kb in knowledge_bases]),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.id)
    )
    by_id: dict[str, str] = {}
    by_filename: dict[str, list[str]] = {}
    by_title: dict[str, list[str]] = {}
    for document_id, title, filename in rows:
        key = str(document_id)
        by_id[key] = key
        if filename:
            by_filename.setdefault(filename.casefold(), []).append(key)
        by_title.setdefault(title.casefold(), []).append(key)
    resolved: dict[str, list[str]] = {}
    for reference in wanted:
        try:
            as_id = str(uuid.UUID(reference))
        except ValueError:
            as_id = None
        if as_id is not None and as_id in by_id:
            resolved[reference] = [as_id]
            continue
        folded = reference.casefold()
        resolved[reference] = list(by_filename.get(folded) or by_title.get(folded) or [])
    return resolved


def relevant_keys(references: Sequence[str], resolution: dict[str, list[str]]) -> list[str]:
    """The relevance labels of one item: matched document IDs and `unresolved:` placeholders."""
    keys: list[str] = []
    for reference in references:
        matched = resolution.get(reference) or [UNRESOLVED + reference]
        for key in matched:
            if key not in keys:
                keys.append(key)
    return keys


def _listed(values: list[str]) -> str:
    shown = ", ".join(values[:_LISTED])
    return shown + (f", and {len(values) - _LISTED} more" if len(values) > _LISTED else "")


def resolution_warnings(resolution: dict[str, list[str]]) -> list[str]:
    unresolved = [reference for reference, ids in resolution.items() if not ids]
    ambiguous = [reference for reference, ids in resolution.items() if len(ids) > 1]
    warnings: list[str] = []
    if unresolved:
        warnings.append(
            f"{len(unresolved)} relevant document reference(s) match no document in the evaluated knowledge "
            f"bases: {_listed(unresolved)}. They still count as relevant documents that cannot be retrieved."
        )
    if ambiguous:
        warnings.append(
            f"{len(ambiguous)} relevant document reference(s) match several documents, and each of those "
            f"documents counts as relevant: {_listed(ambiguous)}."
        )
    return warnings
