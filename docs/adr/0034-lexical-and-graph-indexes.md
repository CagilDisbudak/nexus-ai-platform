# ADR-0034: Lexical and graph indexes (Elasticsearch and Neo4j)

- Status: Accepted
- Date: 2026-12-07

## Context

The requirements name the remaining retrieval stores:

- RAG-006: Hybrid retrieval with Elasticsearch plus Qdrant, and GraphRAG.
- RAG-002: full-text indexing and optional graph extraction in the ingestion pipeline.
- RAG-008: mandatory organization and workspace filters on every vector, lexical, and graph query.
- CODE-003: the code graph explorable in Neo4j, deferred from Phase 6 (ADR-0031).

ARCHITECTURE puts Elasticsearch and Neo4j in the enterprise profile as derived, rebuildable stores. PostgreSQL stays
the source of truth.

## Decision

**Optional and derived.**

- Both indexes are enabled by URL settings (`NEXUS_KNOWLEDGE_LEXICAL_URL`, `NEXUS_KNOWLEDGE_GRAPH_URL`) and run in
  the Compose profile `enterprise` (`make up-enterprise`).
- Without them, the hybrid and GraphRAG strategies report themselves unavailable with the reason, and everything
  else works.
- `nexus-knowledge rebuild-lexical` and `rebuild-graph` recreate both indexes from PostgreSQL.
- Readiness reports their state but does not depend on them.

**Elasticsearch (lexical).**

- Stores: one index (`nexus-chunks`) with a strict mapping: keyword tenant fields, chunk `text` with the standard
  analyzer plus an English-stemmed subfield, and `section`.
- Writes: the ingestion worker writes the searchable chunks of a version after Qdrant and before the version becomes
  ready. Superseded versions, deleted documents, and purged knowledge bases are removed by delete-by-query.
- Search: BM25 (`multi_match` over text, stemmed text, and section). The tenant and knowledge base filters sit in
  `bool.filter`, outside the user's text.
- Client: the REST API through httpx; four endpoints do not justify a client library.
- Security: security is enabled (basic authentication). HTTP stays unencrypted on the internal Compose network, and
  no port is published.

**Neo4j (graph).** The official driver (6.4).

- Every node carries `organization_id` and `workspace_id`, and every query filters both.
- Values are always parameters. Labels and relationship types come from allowlists in code.

**Document entity graph.**

- Structure: `(:Chunk)-[:MENTIONS {count}]->(:Entity)`, plus `(:Entity)-[:CO_OCCURS {weight}]-(:Entity)` for
  entities mentioned in the same chunk.
- Entity extraction is a deterministic heuristic (`entities.py`), not a model, and is labeled as such:
  - parenthesized definitions with their acronyms;
  - capitalized multi-word phrases;
  - backticked terms;
  - code identifiers;
  - acronyms.
- GraphRAG local search:
  1. Match the entities named in the question (keys and aliases), and take their ten strongest co-occurring
     neighbors.
  2. Score each chunk 1.0 per matched entity it mentions, plus 0.3 × the neighbor's normalized co-occurrence weight
     per neighbor it mentions.

**Code graph projection (CODE-003).**

- The current version of each repository is projected with the labels Repository, File, Module, Class, Function,
  Endpoint, DatabaseModel, Test, Dependency, and External.
- Its relationships are IMPORTS, CONTAINS, CALLS, EXTENDS, IMPLEMENTS, EXPOSES, REFERENCES, TESTS, and DEPENDS_ON,
  each with provenance, confidence, and line.
- A new version replaces the projection; purging the repository deletes it.
- It is explorable in Neo4j Browser on `127.0.0.1:8309` (Bolt on 8310). Browser access is an operator tool: Neo4j
  Community has one database user, so tenant users explore the graph through the dashboard (PostgreSQL), not
  Browser.

**Consistency.** Index writes happen before a version is marked ready. A configured index that is unavailable makes
the job retry, like Qdrant. Chunks of superseded versions may stay until their cleanup succeeds, and the retrieval
layer's PostgreSQL re-check never returns them.

## Alternatives

- **PostgreSQL full-text search instead of Elasticsearch:** no extra service. It was rejected because the
  requirements and the architecture assign lexical retrieval to Elasticsearch. A PostgreSQL lexical backend could
  still be added behind the `LexicalSearch` protocol.
- **OpenSearch:** API-compatible for this use; Elasticsearch follows the requirements.
- **LLM-based entity and relation extraction (Microsoft GraphRAG style):** richer graphs, but it needs a model and a
  budget at ingestion time and an identity for the worker. The heuristic graph works offline and is honest about what
  it is. Model-based extraction can be added later as an opt-in per knowledge base.
- **Neo4j as the code graph's source of truth:** rejected in ADR-0031.

## Consequences

- The enterprise profile adds about 2 GB of memory (two 1 GB containers).
- Ingestion takes slightly longer when the indexes are enabled.
- Existing data needs a rebuild when the indexes are enabled later.

## Trade-offs

- **Co-occurrence weights:** recomputed per knowledge base on every document write. This is simple and always
  consistent, but it is proportional to the knowledge base's size.
- **Heuristic extraction:** misses entities written in lowercase, and the graph only links what the documents
  spell out.
- **Neo4j Community:** a single database, so tenant isolation in the graph relies on the query filters.

## Current implementation status

Implemented in Phase 7: `lexical.py`, `graph_store.py`, `entities.py`, `rebuild.py`, `retrieval/searchers.py`, the
ingestion and code-indexing hooks, the Compose profile, and the CLI commands.

`test_indexes.py` runs against real Elasticsearch 9.5 and Neo4j 2026.10 containers and covers:

- tenant and knowledge base isolation;
- BM25 search with stemming;
- deletion;
- GraphRAG ranking checked against the scoring formula;
- ingestion feeding the hybrid and graph strategies;
- the code graph projection of `examples/banking-api`, with label and relationship counts equal to PostgreSQL;
- rebuilds.
