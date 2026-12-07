"""Cross-encoder reranking (RAG-006 Reranking, ADR-0033).

`FastEmbedReranker` scores (question, passage) pairs with a local cross-encoder through ONNX Runtime
(fastembed); the image contains the model, so nothing is downloaded at runtime. Scores are the model's relevance
logits: higher is better, and they are comparable only within one question. `DeterministicReranker` is a
labeled word-overlap scorer for tests and offline development; the configuration rejects it in production.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from nexus_knowledge.config import Settings
from nexus_knowledge.embeddings import EmbeddingError

DETERMINISTIC_RERANKER = "nexus/deterministic-overlap-v1"
_WORD = re.compile(r"\w+")


class FastEmbedReranker:
    simulated = False

    def __init__(self, model: str, *, cache_dir: str | None, threads: int | None) -> None:
        self.model = model
        self._cache_dir = cache_dir
        self._threads = threads
        self._engine: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._engine is None:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                supported = {item["model"] for item in TextCrossEncoder.list_supported_models()}
                if self.model not in supported:
                    raise EmbeddingError(
                        f"Reranking model {self.model!r} is not supported by fastembed."
                    )
                try:
                    self._engine = TextCrossEncoder(
                        self.model, cache_dir=self._cache_dir, threads=self._threads
                    )
                except Exception as exc:
                    raise EmbeddingError(
                        f"Cannot load reranking model {self.model}: {exc}"
                    ) from exc
            return self._engine

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        engine = self._load()
        try:
            return [float(value) for value in engine.rerank(query, passages, batch_size=16)]
        except Exception as exc:
            raise EmbeddingError(f"Reranking failed: {type(exc).__name__}") from exc


class DeterministicReranker:
    """Share of the question's distinct words found in the passage. Labeled `simulated`: tests only."""

    model = DETERMINISTIC_RERANKER
    simulated = True

    def score(self, query: str, passages: list[str]) -> list[float]:
        wanted = {word.lower() for word in _WORD.findall(query)}
        if not wanted:
            return [0.0 for _ in passages]
        return [
            len(wanted & {word.lower() for word in _WORD.findall(passage)}) / len(wanted)
            for passage in passages
        ]


_cache: dict[str, FastEmbedReranker | DeterministicReranker] = {}
_cache_lock = threading.Lock()


def get_reranker(settings: Settings) -> FastEmbedReranker | DeterministicReranker:
    """The process-wide reranker (the model loads on first use)."""
    key = f"{settings.reranker_backend}:{settings.reranker_model}"
    with _cache_lock:
        reranker = _cache.get(key)
        if reranker is None:
            if settings.reranker_backend == "deterministic":
                reranker = DeterministicReranker()
            else:
                reranker = FastEmbedReranker(
                    settings.reranker_model,
                    cache_dir=settings.embedding_cache_dir,
                    threads=settings.embedding_threads,
                )
            _cache[key] = reranker
        return reranker
