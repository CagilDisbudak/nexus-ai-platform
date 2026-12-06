# ADR-0019: Qdrant for vector retrieval, with mandatory tenant filters

- Status: Accepted
- Date: 2026-12-06

## Context

Classic RAG needs nearest-neighbor search over chunk embeddings. Retrieval must never return another
organization's or workspace's data (RAG-008, DEMO-007), and the vector store holds derived data that must be
rebuildable from PostgreSQL (ADR-0007). The brief asks why Qdrant is used (brief §32, topic 8).

## Decision

- **Qdrant 1.20.3** (`qdrant/qdrant:v1.20.3`) with the official Python client 1.20.0, protected by an API key
  from `.env`, telemetry disabled, bound to `127.0.0.1` on the host.
- **Collections per embedding model:** `nexus_chunks_<backend>_<model>_<dimension>`, cosine distance. A
  knowledge base records its model and dimension, and a collection rejects vectors of another dimension, so
  vectors of different models are never mixed (RAG-005).
- **Tenant payload and indexes:** every point carries `organization_id` (keyword index with `is_tenant`),
  `workspace_id`, `knowledge_base_id`, `document_id`, and `version_id`. Point IDs are chunk IDs.
- **Scope is mandatory in code:** `VectorIndex` methods require a `TenantScope`; the index itself writes the
  tenant fields into payloads and adds them to every search, delete, and count filter. There is no unscoped
  search method.
- **Defense in depth:** every hit is re-checked in PostgreSQL — same organization and workspace, a selected
  knowledge base, a document that is not deleted, and the document's current version. Stale or foreign
  vectors can therefore never be cited.

## Alternatives

- **pgvector in PostgreSQL:** fewer moving parts and transactional with metadata, but HNSW indexes on large
  tables compete with OLTP load in the service database, and the brief expects a dedicated vector store that
  later phases (hybrid retrieval, ADR in Phase 7) build on.
- **Collection per tenant:** strong separation, but thousands of collections are costly in Qdrant; payload
  partitioning with a tenant index is Qdrant's recommended multitenancy model.
- **Weaviate, Milvus:** capable, but heavier to operate locally; Qdrant runs in about 70 MB at idle.

## Consequences

- Cross-tenant retrieval is prevented twice: by the Qdrant filter and by the PostgreSQL re-check. Tests store
  identical vectors for two tenants and prove that neither scope can see the other's points.
- Vectors are rebuildable from chunk rows; Qdrant data loss means re-embedding, not data loss.

## Trade-offs

- Scores from different embedding models are not comparable; a query that spans knowledge bases with
  different models merges results by score (fusion strategies arrive with Phase 7).
- The default HNSW parameters are used; tuning is deferred until there are measurements at scale.

## Current implementation status

Implemented in Phase 3 (`services/knowledge-engine/src/nexus_knowledge/vectors.py`, `answering.py`). Tests run
against a real Qdrant container.
