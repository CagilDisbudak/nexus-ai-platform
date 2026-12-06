# ADR-0020: Local embeddings with sentence-transformers models on ONNX Runtime

- Status: Accepted
- Date: 2026-12-06

## Context

RAG-005 requires local embeddings from sentence-transformers models, recorded model names, and no mixing of
incompatible vectors. NexusAI must work offline and without API keys. The default installation has to fit in
a shared Docker VM with a few gigabytes of memory, and CI runs on x86 runners where the default PyTorch wheels
pull several gigabytes of CUDA libraries.

## Decision

- **Runtime:** fastembed 0.9.1 runs sentence-transformers models exported to ONNX on ONNX Runtime 1.32 —
  no PyTorch. The models are the same; only the inference runtime differs.
- **Default model:** `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, Apache-2.0, about 90 MB),
  baked into the image at build time; the service runs with `HF_HUB_OFFLINE=1` and never downloads at runtime.
- **Measured default threshold:** on 2026-12-06 the model scored relevant question–passage pairs at 0.69–0.78
  and unrelated ones below 0.18 (cosine). `BAAI/bge-small-en-v1.5` scored relevant pairs similarly (0.78–0.80)
  but unrelated ones up to 0.51, which makes a fixed "insufficient evidence" threshold unreliable. MiniLM
  with a default threshold of **0.35** was chosen; each knowledge base can override it, and other fastembed
  models start at 0.5.
- **Chunk text for embedding** is prefixed with its section path, so short chunks keep their context.
  Default chunk sizes (800 characters, 200 tokens) stay below the model's 256-token input limit.
- **Token chunking** uses the model's own tokenizer, with truncation disabled.
- **Deterministic embedder:** a feature-hashing embedder labeled `simulated` (wording, not meaning) for tests
  and offline demos. The configuration rejects it in production, and every answer built on it carries a
  warning.

## Alternatives

- **sentence-transformers on PyTorch:** the reference implementation, but adds 1–3 GB to the image (and CUDA
  wheels on x86) for the same models; kept as a possible optional backend.
- **Embeddings through the LLM gateway (OpenAI-compatible APIs, LM Studio's embedding models, Bedrock):** useful
  and planned (RAG-005 lists them; Bedrock is Phase 10), but it would make the default installation depend on
  an external or host service.
- **bge-small-en-v1.5 as default:** stronger on some benchmarks, but its compressed score range defeats the
  insufficient-evidence decision (measured above).

## Consequences

- Retrieval works offline in the default installation; the model runs on CPU in both the API (questions) and
  the worker (chunks).
- MiniLM is an English model; multilingual corpora need a different model per knowledge base.

## Trade-offs

- Structure-unaware strategies (fixed, token) can split a heading's content across chunks; measured with the
  real model, a token-chunked passage about card limits scored just under the threshold, while heading-aware
  chunks scored well above it. Heading-aware or recursive chunking is recommended for structured documents.
- Changing a knowledge base's model requires re-indexing (planned with Phase 7's evaluation tooling).

## Current implementation status

Implemented in Phase 3 (`services/knowledge-engine/src/nexus_knowledge/embeddings.py`, `chunking.py`). An opt-in
test (`NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1`) runs ingestion and retrieval with the real model.
