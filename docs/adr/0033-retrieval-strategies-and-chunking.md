# ADR-0033: Retrieval strategies and advanced chunking

- Status: Accepted
- Date: 2026-12-07

## Context

Phase 3 shipped one retrieval strategy: dense search in Qdrant with a PostgreSQL re-check of every hit
(ADR-0021). The requirements ask for more:

- RAG-006: Classic, Reranking, Multi-Query, RAG-Fusion (Reciprocal Rank Fusion), Hybrid (Elasticsearch plus
  Qdrant), Self-RAG-inspired (labeled as distinct from the trained Self-RAG model), Corrective RAG (external
  retrieval disabled by default for sensitive workspaces), and GraphRAG, all behind one interface.
- RAG-004: code-aware and parent-child chunking next to the existing strategies.
- EVAL-001: a playground that compares strategies side by side, with chunks, answers, citations, latency,
  tokens, and cost.

Strategies must never weaken tenant isolation (RAG-008) or citation integrity (RAG-007), and model calls must
stay subject to the caller's model permissions, data classification, and budgets.

## Decision

**One interface.** `nexus_knowledge.retrieval` defines the contract (`base.py`):

- `run_strategy(ctx, key, question, params)` returns a `StrategyRun`: passages (best first, numbered from 1),
  steps (name, detail, latency), model usage, and warnings.
- `answer_with_strategy` also composes the answer (`answering.compose_answer`, extractive or generative) and
  returns both.
- The query API, the RAG Playground, and evaluation runs (ADR-0035) all use the same function.

**Every hit goes through `retrieval.search.resolve`.** Hits from Qdrant, Elasticsearch, and Neo4j are only chunk
IDs with scores. `resolve` loads them from PostgreSQL with the caller's organization, workspace, and selected
knowledge bases, drops deleted documents and non-current versions, maps child chunks to their parents, and
removes duplicates. No index can return text that this check did not approve.

**Strategies.**

| Key | Behavior | Model calls |
|---|---|---|
| `classic` | Dense search (Qdrant) with the knowledge base's similarity threshold | none |
| `rerank` | Dense candidates re-scored by a local cross-encoder | none |
| `multi_query` | The model writes query variants; dense search for each; every chunk keeps its best score | 1 |
| `rag_fusion` | The same variants, merged with Reciprocal Rank Fusion (k = 60) | 1 |
| `hybrid` | Dense and BM25 (Elasticsearch, ADR-0034) lists merged with Reciprocal Rank Fusion | none |
| `self_rag` | Self-RAG-inspired: relevance grades (ISREL), one query rewrite when nothing is relevant, answer, support check (ISSUP); an unsupported answer is regenerated once with stricter instructions and then withheld | 1 to 5 |
| `corrective` | Corrective RAG: a retrieval evaluator grades passages correct, ambiguous, or incorrect; correct passages are kept; otherwise the query is rewritten and the knowledge base searched again, and an all-incorrect first round is re-graded | 1 to 3 |
| `graph` | GraphRAG local search over the knowledge base's entity graph (Neo4j, ADR-0034) | none |

Any strategy can also rerank its candidates (`rerank: true`).

**Labeling.** The Self-RAG strategy uses a general model with reflection prompts; it is labeled "Self-RAG-inspired;
not the trained Self-RAG model" in the API and the dashboard. Corrective RAG never uses external web retrieval;
when it rewrites a query, a step and a warning say so.

**Reranker.** fastembed's ONNX cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (Apache-2.0, about 80 MB). It is
downloaded into the image at build time, like the embedding model (ADR-0020), and at most
`NEXUS_KNOWLEDGE_MAX_RERANK_CANDIDATES` (50) passages are scored per question. A word-overlap reranker exists
for tests only; it is labeled `simulated`, and the configuration rejects it in production.

**Model calls.** Query variants, rewrites, grades, and support checks go through the LLM gateway at temperature 0
with the caller's credential (or the evaluation run's delegation). Prompts ask for JSON and mark passages as
untrusted data. Replies are parsed defensively. A reply without the requested shape is recorded as a failed step,
and the strategy falls back to a documented default: search only the question, keep the passages, or return no
passages. It never guesses grades.

**Usage and cost.** Every gateway call adds its tokens, cost, and model alias to the strategy's usage, kept apart
from the answer's own usage. Both are reported, as is their total.

**Code-aware chunking (`code`).**

- Source files (Python, JavaScript, TypeScript and TSX, Java) are accepted as documents.
- Extraction keeps indentation and records Tree-sitter definition names (`Account.withdraw`) as sections, so
  citations point at symbols.
- The chunker cuts at top-level definitions, splits large classes at their members, keeps comments above a
  definition with it, and merges small neighbors up to the chunk size (default 1,500 characters).
- Non-code documents in a `code` knowledge base use the Markdown heading strategy.

**Parent-child chunking (`parent_child`).**

- Heading-aware parents of `parent_chunk_size` characters (default 1,600; at least twice the child size, at
  most 16,000) are split into children of `chunk_size` characters (default 400, overlap 50).
- `chunks.kind` is `chunk`, `parent`, or `child`, and `chunks.parent_id` links a child to its parent.
- Only children are embedded and indexed. Retrieval returns the parent as the passage and the matching child as
  `matched_passage`.

## Alternatives

- **One endpoint per strategy:** duplicates authorization, knowledge base selection, and answer composition,
  and makes side-by-side comparison harder.
- **A RAG framework (LangChain retrievers, LlamaIndex):** adds a large dependency for logic of about 500 lines,
  and hides the tenant re-check and the step records that the playground and evaluations need.
- **The trained Self-RAG model:** needs a specific fine-tuned model and its special reflection tokens. A general
  model with reflection prompts works with any model the gateway serves, and the label makes the difference
  explicit.
- **Web search in Corrective RAG:** would send questions outside the deployment. No connector exists, and
  sensitive workspaces must never use one; a later connector would be opt-in per workspace.
- **Reranking through an LLM:** slower and costlier per passage than a local cross-encoder, and less consistent.

## Consequences

- Strategies are comparable on the same question, with the same tenant checks and citation rules.
- Model-based strategies cost one to five gateway calls more than classic retrieval; the playground shows this
  per strategy.
- Parent-child knowledge bases store more rows than they embed; `chunk_count` counts searchable chunks.

## Trade-offs

- Grading prompts truncate passages to 1,200 characters.
- Small local models may not follow the JSON instructions. The fallbacks keep results correct, but such a model
  then gains nothing from Self-RAG or Corrective RAG.
- Code chunking does not name functions assigned to variables (`const handler = () => {}`).

## Current implementation status

Implemented in Phase 7:

- `nexus_knowledge/retrieval/` (base, search, fusion, model calls, rerank, strategies, searchers),
  `answering.compose_answer`, `api/playground.py`, the `strategy` and `rerank` parameters of `api/query.py`,
  `code_chunking.py`, the chunking changes, and migration 0003.
- Tests:
  - `test_retrieval_strategies.py`: every strategy and its fallbacks through the playground, the query API, and
    tenant scoping;
  - `test_advanced_chunking.py`: code and parent-child chunking as units and end to end;
  - hand-computed Reciprocal Rank Fusion.
