"""Deterministic metrics against hand-computed examples (Phase 7 acceptance criterion 2).

Each expected value is worked out in the comment next to it, not produced by the code under test.
"""

from __future__ import annotations

import pytest

from nexus_knowledge.evaluation.metrics import (
    CitedPassage,
    citation_correctness,
    document_ranking,
    evidence_recall,
    mean,
    ndcg_at_k,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)


def test_document_ranking_keeps_first_appearance_within_k() -> None:
    assert document_ranking(["A", "B", "A", "C", "D"], 5) == ["A", "B", "C", "D"]
    assert document_ranking(["A", "B", "C"], 2) == ["A", "B"]
    assert document_ranking([], 5) == []


def test_two_relevant_documents_ranked_first_and_third() -> None:
    # Passages A, B, A, C, D → documents [A, B, C, D]; relevant {A, C}; K = 5.
    ranking = document_ranking(["A", "B", "A", "C", "D"], 5)
    relevant = {"A", "C"}
    assert precision_at_k(ranking, relevant, 5) == pytest.approx(0.4)  # 2 relevant / 5 positions
    assert recall_at_k(ranking, relevant, 5) == pytest.approx(1.0)  # 2 of 2 relevant found
    assert reciprocal_rank(ranking, relevant) == pytest.approx(1.0)  # A is first
    # DCG = 1/log2(2) + 1/log2(4) = 1 + 0.5 = 1.5; IDCG = 1/log2(2) + 1/log2(3) = 1.6309297535714575
    assert ndcg_at_k(ranking, relevant, 5) == pytest.approx(0.9197207891481876)


def test_single_relevant_document_in_third_position() -> None:
    ranking = ["A", "B", "C"]
    relevant = {"C"}
    assert precision_at_k(ranking, relevant, 3) == pytest.approx(1 / 3)
    assert recall_at_k(ranking, relevant, 3) == pytest.approx(1.0)
    assert reciprocal_rank(ranking, relevant) == pytest.approx(1 / 3)
    # DCG = 1/log2(4) = 0.5; IDCG = 1/log2(2) = 1
    assert ndcg_at_k(ranking, relevant, 3) == pytest.approx(0.5)


def test_three_relevant_documents_one_never_retrieved() -> None:
    ranking = ["B", "A", "D", "C"]
    relevant = {"A", "C", "E"}
    assert precision_at_k(ranking, relevant, 4) == pytest.approx(0.5)  # A, C of 4 positions
    assert recall_at_k(ranking, relevant, 4) == pytest.approx(2 / 3)  # E is missing
    assert reciprocal_rank(ranking, relevant) == pytest.approx(0.5)  # A at position 2
    # DCG = 1/log2(3) + 1/log2(5) = 0.6309297535714575 + 0.43067655807339306 = 1.0616063116448506
    # IDCG (3 relevant, K = 4) = 1 + 0.6309297535714575 + 0.5 = 2.1309297535714578
    assert ndcg_at_k(ranking, relevant, 4) == pytest.approx(0.49818925746641285)
    # K = 2 looks only at [B, A]: precision 1/2, recall 1/3, DCG = 1/log2(3), IDCG = 1 + 1/log2(3)
    assert precision_at_k(ranking, relevant, 2) == pytest.approx(0.5)
    assert recall_at_k(ranking, relevant, 2) == pytest.approx(1 / 3)
    assert ndcg_at_k(ranking, relevant, 2) == pytest.approx(0.6309297535714575 / 1.6309297535714575)


def test_short_ranking_counts_missing_positions_as_not_relevant() -> None:
    # Only one document came back for K = 5; it is relevant.
    assert precision_at_k(["A"], {"A"}, 5) == pytest.approx(0.2)
    assert recall_at_k(["A"], {"A"}, 5) == pytest.approx(1.0)
    assert ndcg_at_k(["A"], {"A"}, 5) == pytest.approx(1.0)


def test_nothing_relevant_retrieved_scores_zero() -> None:
    ranking = ["A", "B"]
    assert precision_at_k(ranking, {"Z"}, 2) == 0.0
    assert recall_at_k(ranking, {"Z"}, 2) == 0.0
    assert reciprocal_rank(ranking, {"Z"}) == 0.0
    assert ndcg_at_k(ranking, {"Z"}, 2) == 0.0
    assert precision_at_k([], {"Z"}, 3) == 0.0


def test_metrics_are_undefined_without_labels() -> None:
    assert precision_at_k(["A"], set(), 5) is None
    assert recall_at_k(["A"], set(), 5) is None
    assert reciprocal_rank(["A"], set()) is None
    assert ndcg_at_k(["A"], set(), 5) is None
    assert evidence_recall(["anything"], []) is None
    assert evidence_recall(["anything"], ["   "]) is None


def test_evidence_recall_normalizes_case_and_whitespace() -> None:
    passages = ["The daily limit is\n  EUR 5,000 per customer.", "Unrelated text."]
    evidence = ["daily limit is EUR 5,000", "requires two approvers"]
    assert evidence_recall(passages, evidence) == pytest.approx(0.5)  # 1 of 2 found
    assert evidence_recall([], evidence) == 0.0


def test_citation_correctness_counts_relevant_documents_or_quoted_evidence() -> None:
    citations = [
        CitedPassage("A", "Limits are reviewed yearly."),  # relevant document
        CitedPassage("B", "Changes need Two  Approvers."),  # quotes expected evidence
        CitedPassage("C", "Office hours."),  # neither
    ]
    assert citation_correctness(citations, {"A"}, ["two approvers"]) == pytest.approx(2 / 3)
    assert citation_correctness(citations, {"A"}, []) == pytest.approx(1 / 3)
    assert citation_correctness([], {"A"}, []) is None  # no citations
    assert citation_correctness(citations, set(), []) is None  # no labels


def test_mean_ignores_undefined_values_and_percentile_uses_nearest_rank() -> None:
    assert mean([0.5, None, 1.0]) == pytest.approx(0.75)
    assert mean([None, None]) is None
    assert mean([]) is None
    latencies = [400.0, 100.0, 300.0, 200.0]
    assert percentile(latencies, 0.5) == 200.0  # rank ceil(0.5 * 4) = 2 → 200
    assert percentile(latencies, 0.95) == 400.0  # rank ceil(3.8) = 4 → 400
    assert percentile([], 0.5) is None
