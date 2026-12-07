"""Deterministic retrieval and citation metrics for RAG evaluation (EVAL-003, ADR-0035).

Every function is pure and states its exact definition, so results can be recomputed from an export.

Ranking unit: the document. A strategy returns ranked passages; the document ranking is the order in which
documents first appear among the top-K passages (``document_ranking``). Relevance labels are the dataset
item's relevant documents (binary relevance). With no relevant documents labeled, ranking metrics are
undefined (``None``) rather than zero.

- Precision@K = |relevant ∩ D_K| / K, where D_K is the document ranking of the top-K passages. Positions a
  strategy did not fill count as non-relevant (BEIR convention).
- Recall@K = |relevant ∩ D_K| / |relevant|.
- MRR (reciprocal rank) = 1 / position of the first relevant document in D_K, or 0 when none is retrieved.
- NDCG@K = DCG / IDCG with binary gains: DCG = Σ_i rel_i / log2(i + 1) over D_K (positions from 1),
  IDCG = Σ_{i=1}^{min(K, |relevant|)} 1 / log2(i + 1).
- Evidence recall = share of expected evidence strings found in the text of the top-K passages, after
  case folding and whitespace normalization. ``None`` without expected evidence.
- Citation correctness = share of the answer's citations that point to a relevant document or quote expected
  evidence. ``None`` when the answer has no citations or the item has neither label.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Case-folded text with runs of whitespace collapsed to one space."""
    return _SPACE.sub(" ", text).strip().casefold()


def document_ranking(passage_documents: Sequence[str], k: int) -> list[str]:
    """Documents in order of first appearance among the top-``k`` passages."""
    ranking: list[str] = []
    for document in passage_documents[:k]:
        if document not in ranking:
            ranking.append(document)
    return ranking


def precision_at_k(ranking: Sequence[str], relevant: set[str], k: int) -> float | None:
    if not relevant or k <= 0:
        return None
    return sum(1 for document in ranking[:k] if document in relevant) / k


def recall_at_k(ranking: Sequence[str], relevant: set[str], k: int) -> float | None:
    if not relevant or k <= 0:
        return None
    return sum(1 for document in ranking[:k] if document in relevant) / len(relevant)


def reciprocal_rank(ranking: Sequence[str], relevant: set[str]) -> float | None:
    if not relevant:
        return None
    for position, document in enumerate(ranking, start=1):
        if document in relevant:
            return 1 / position
    return 0.0


def ndcg_at_k(ranking: Sequence[str], relevant: set[str], k: int) -> float | None:
    if not relevant or k <= 0:
        return None
    dcg = sum(
        1 / math.log2(position + 1)
        for position, document in enumerate(ranking[:k], start=1)
        if document in relevant
    )
    ideal = sum(1 / math.log2(position + 1) for position in range(1, min(k, len(relevant)) + 1))
    return dcg / ideal


def evidence_recall(passages: Iterable[str], evidence: Sequence[str]) -> float | None:
    wanted = [normalize(item) for item in evidence if normalize(item)]
    if not wanted:
        return None
    haystack = [normalize(passage) for passage in passages]
    found = sum(1 for item in wanted if any(item in passage for passage in haystack))
    return found / len(wanted)


@dataclass(frozen=True, slots=True)
class CitedPassage:
    document: str
    text: str


def citation_correctness(
    citations: Sequence[CitedPassage], relevant: set[str], evidence: Sequence[str]
) -> float | None:
    wanted = [normalize(item) for item in evidence if normalize(item)]
    if not citations or (not relevant and not wanted):
        return None
    correct = 0
    for citation in citations:
        text = normalize(citation.text)
        if citation.document in relevant or any(item in text for item in wanted):
            correct += 1
    return correct / len(citations)


def mean(values: Iterable[float | None]) -> float | None:
    """Mean of the defined values; ``None`` when no value is defined."""
    defined = [value for value in values if value is not None]
    return sum(defined) / len(defined) if defined else None


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile (``fraction`` in (0, 1]); ``None`` for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]
