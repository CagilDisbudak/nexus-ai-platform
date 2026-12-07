"""Merging ranked lists: Reciprocal Rank Fusion and best-score merging."""

from __future__ import annotations

import uuid

from nexus_knowledge.retrieval.base import Ranked


def reciprocal_rank_fusion(lists: list[Ranked], *, k: int = 60) -> Ranked:
    """RRF (Cormack, Clarke, and Büttcher, 2009): score(d) = Σ over lists of 1 / (k + rank(d)), ranks from 1.

    Ties keep the order of first appearance across the lists, so results are deterministic.
    """
    scores: dict[uuid.UUID, float] = {}
    first_seen: dict[uuid.UUID, int] = {}
    for ranked in lists:
        for rank, (item, _score) in enumerate(ranked, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
            first_seen.setdefault(item, len(first_seen))
    return sorted(scores.items(), key=lambda pair: (-pair[1], first_seen[pair[0]]))


def max_merge(lists: list[Ranked]) -> Ranked:
    """Each item keeps its best score across the lists; ties keep the order of first appearance."""
    scores: dict[uuid.UUID, float] = {}
    first_seen: dict[uuid.UUID, int] = {}
    for ranked in lists:
        for item, score in ranked:
            if item not in scores or score > scores[item]:
                scores[item] = score
            first_seen.setdefault(item, len(first_seen))
    return sorted(scores.items(), key=lambda pair: (-pair[1], first_seen[pair[0]]))
