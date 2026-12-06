"""Embedding backends (RAG-005, ADR-0020).

`FastEmbedEmbedder` runs sentence-transformers models locally through ONNX Runtime (fastembed), without
PyTorch. `DeterministicEmbedder` is a labeled, non-semantic feature-hashing embedder for tests and offline
development; the configuration rejects it in production. A knowledge base records the backend, model, and
dimension it was created with, and its vectors live in a collection specific to that combination.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import math
import re
import threading
from typing import Any, Protocol

from nexus_knowledge.chunking import RegexTokenizer, Span, Tokenizer
from nexus_knowledge.config import Settings

DETERMINISTIC_MODEL = "nexus/deterministic-hashing-v1"
_DETERMINISTIC_DIMENSION = 256
_TOKEN = re.compile(r"\w+")


class EmbeddingError(RuntimeError):
    """The embedding model could not be loaded or run (retryable)."""


class Embedder(Protocol):
    backend: str
    model: str
    simulated: bool

    @property
    def dimension(self) -> int: ...
    @property
    def tokenizer(self) -> Tokenizer: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def collection_name(backend: str, model: str, dimension: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", f"{backend}_{model}".lower()).strip("_")
    return f"nexus_chunks_{slug[:80]}_{dimension}"


class _HfTokenizer:
    def __init__(self, tokenizer: Any) -> None:
        self._tokenizer = tokenizer

    def offsets(self, text: str) -> list[Span]:
        encoding = self._tokenizer.encode(text, add_special_tokens=False)
        return [(start, end) for start, end in encoding.offsets if end > start]


class FastEmbedEmbedder:
    backend = "fastembed"
    simulated = False

    def __init__(self, model: str, *, cache_dir: str | None, threads: int | None) -> None:
        from fastembed import TextEmbedding

        supported = {item["model"]: item for item in TextEmbedding.list_supported_models()}
        if model not in supported:
            raise EmbeddingError(f"Embedding model {model!r} is not supported by fastembed.")
        self.model = model
        self._dimension = int(supported[model]["dim"])
        self._cache_dir = cache_dir
        self._threads = threads
        self._engine: Any = None
        self._tokenizer: Tokenizer | None = None
        self._lock = threading.Lock()

    @property
    def dimension(self) -> int:
        return self._dimension

    def _load(self) -> Any:
        with self._lock:
            if self._engine is None:
                from fastembed import TextEmbedding

                try:
                    self._engine = TextEmbedding(
                        self.model, cache_dir=self._cache_dir, threads=self._threads
                    )
                except Exception as exc:
                    raise EmbeddingError(
                        f"Cannot load embedding model {self.model}: {exc}"
                    ) from exc
                inner = getattr(getattr(self._engine, "model", None), "tokenizer", None)
                if inner is not None:
                    # fastembed truncates to the model's maximum length; chunking needs the whole text.
                    full = copy.deepcopy(inner)
                    full.no_truncation()
                    full.no_padding()
                    self._tokenizer = _HfTokenizer(full)
                else:
                    self._tokenizer = RegexTokenizer()
            return self._engine

    @property
    def tokenizer(self) -> Tokenizer:
        self._load()
        if self._tokenizer is None:
            raise EmbeddingError("The embedding model has no tokenizer.")
        return self._tokenizer

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        engine = self._load()
        try:
            return [vector.tolist() for vector in engine.passage_embed(texts, batch_size=32)]
        except Exception as exc:
            raise EmbeddingError(f"Embedding failed: {type(exc).__name__}") from exc

    def embed_query(self, text: str) -> list[float]:
        engine = self._load()
        try:
            return [float(value) for value in next(iter(engine.query_embed([text])))]
        except Exception as exc:
            raise EmbeddingError(f"Embedding failed: {type(exc).__name__}") from exc


class DeterministicEmbedder:
    """Feature hashing of words and word pairs: overlapping wording scores high, meaning is ignored.

    Labeled `simulated`: it exists so tests and offline demos run without a model download.
    """

    backend = "deterministic"
    model = DETERMINISTIC_MODEL
    simulated = True

    @property
    def dimension(self) -> int:
        return _DETERMINISTIC_DIMENSION

    @property
    def tokenizer(self) -> Tokenizer:
        return RegexTokenizer()

    def _vector(self, text: str) -> list[float]:
        words = [word.lower() for word in _TOKEN.findall(text)]
        features = words + [f"{a} {b}" for a, b in itertools.pairwise(words)]
        vector = [0.0] * _DETERMINISTIC_DIMENSION
        for feature in features:
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % _DETERMINISTIC_DIMENSION
            vector[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


_cache: dict[tuple[str, str], Embedder] = {}
_cache_lock = threading.Lock()


def get_embedder(
    settings: Settings, backend: str | None = None, model: str | None = None
) -> Embedder:
    """The process-wide embedder for a backend and model (models load once per process)."""
    backend = backend or settings.embedding_backend
    model = model or (
        DETERMINISTIC_MODEL if backend == "deterministic" else settings.embedding_model
    )
    key = (backend, model)
    with _cache_lock:
        embedder = _cache.get(key)
        if embedder is None:
            if backend == "deterministic":
                embedder = DeterministicEmbedder()
            elif backend == "fastembed":
                embedder = FastEmbedEmbedder(
                    model,
                    cache_dir=settings.embedding_cache_dir,
                    threads=settings.embedding_threads,
                )
            else:
                raise EmbeddingError(f"Unknown embedding backend {backend!r}.")
            _cache[key] = embedder
        return embedder
