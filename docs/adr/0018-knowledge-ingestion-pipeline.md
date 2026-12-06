# ADR-0018: Knowledge engine and the ingestion pipeline

- Status: Accepted
- Date: 2026-12-06

## Context

Phase 3 lets users upload documents and ask questions answered from them (RAG-001 to RAG-003). Ingestion
(extraction, chunking, embeddings, indexing) can take seconds to minutes, must survive worker crashes and
dependency outages, and must report progress. Uploaded originals must be kept so documents can be re-indexed.
ARCHITECTURE.md planned MinIO for object storage; in 2025–2026 MinIO's community edition stopped publishing
images and was archived, so a maintained S3-compatible alternative was needed.

## Decision

**Service shape.** `services/knowledge-engine` (package `nexus_knowledge`) is one image with three roles:
the FastAPI API (`nexus-knowledge serve`), the Celery worker (`nexus-knowledge worker`), and the migration
job. It owns the `nexus_knowledge` database (knowledge bases, documents, versions, chunks, outbox) and
reaches the control plane (authorization, audit) and the LLM gateway (answers) through their APIs (ADR-0014).

**Shared service kit.** Request context, problem details, control-plane authorization, the audit outbox, and
PATCH schema rules moved from the gateway into `packages/nexus-service`, used by both FastAPI services.

**Uploads.** The API reads at most 20 MiB, decides the media type from the content (PDF signature, DOCX
package layout, NUL-free text), rejects unsafe input (macro-enabled or oversized DOCX packages), hashes the
bytes (SHA-256), stores them under a key built only from IDs, writes the version row and an audit event in one
transaction, and then publishes a job. Identical content is deduplicated (a transaction-scoped advisory lock
serializes concurrent duplicates); a changed document becomes a new version.

**Jobs.** Celery on RabbitMQ (ADR-0006): `acks_late`, `reject_on_worker_lost`, prefetch 1, JSON only, a
durable queue with a dead-letter exchange. Delivery is at least once, so jobs are idempotent: a version is
claimed with one conditional `UPDATE … RETURNING`, chunk IDs are derived from the version ID and chunk
index, and a re-run replaces its own vectors. Transient failures (object store, Qdrant, embedding model)
return the version to `pending` and retry with exponential backoff and jitter, up to five attempts; permanent
ones (unsupported or damaged files, no extractable text) fail it with a stable error code. Failed versions
can be retried from the API. A sweeper in the API re-enqueues versions whose job was lost or whose worker
died. PostgreSQL holds the user-visible status and progress (`queued → extracting → chunking → embedding →
indexing → ready | failed`).

**Versions and deletion.** Only a document's current version (the newest that finished) is searchable;
superseded vectors are deleted. Deleting a document or knowledge base hides it immediately (soft delete) and a
purge job removes vectors, stored files, and rows.

**Object storage.** An `ObjectStore` interface with an S3 implementation (boto3) and a filesystem
implementation for development and tests. Compose runs **SeaweedFS 4.56** (Apache-2.0) with authenticated S3
access; its identity file is generated from `.env` at container start and its telemetry is disabled. Any S3
service (AWS S3 in Phase 10) can replace it through configuration.

## Alternatives

- **MinIO:** the reference choice in ARCHITECTURE.md, but its community edition is archived without official
  images; pinning the last image would freeze security fixes.
- **Garage:** small and S3-compatible, but AGPL-3.0; **RustFS:** Apache-2.0 but young. Both remain possible
  replacements behind the same interface.
- **FastAPI background tasks instead of a queue:** no durability across restarts, no retries, and ingestion
  would compete with request handling.
- **Storing originals in PostgreSQL:** simple, but large binary rows bloat the transactional database and
  backups.

## Consequences

- Uploads return before ingestion finishes; clients poll the version status.
- The image is large (about 930 MB) because it bundles ONNX Runtime and the embedding model (ADR-0020).
- The Compose core profile gains RabbitMQ, Qdrant, SeaweedFS, the API, and the worker (about 1 GB of memory
  in total at idle on the development machine).

## Trade-offs

- A failure between storing the original and committing the version leaves an orphaned object; it is
  harmless (never referenced) and can be swept later.
- Retrieval reads vectors that are eventually consistent with PostgreSQL; the retriever re-checks every hit
  in PostgreSQL (ADR-0019).

## Current implementation status

Implemented in Phase 3: `services/knowledge-engine/src/nexus_knowledge/{api,extraction,chunking,ingestion,jobs,
worker,storage}.py`. Tests cover upload validation, deduplication, versions, transient and permanent failures,
retries, deletion and purge, the S3 store against SeaweedFS, and the queue settings.
