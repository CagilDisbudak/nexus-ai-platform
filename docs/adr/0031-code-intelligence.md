# ADR-0031: Code intelligence in the knowledge engine

- Status: Accepted
- Date: 2026-12-06

## Context

Agents and people need to understand repositories (CODE-001 to CODE-006):

- the repository tree, modules, classes, functions, imports, and reliably identifiable calls;
- API endpoints, database models, tests, and dependency manifests;
- a code graph with verified relationships kept apart from inferred ones;
- semantic code search, impact analysis, and summaries.

Repositories also feed RAG (RAG-001). ARCHITECTURE §16 left open where the code graph lives in the core profile:
PostgreSQL, or Neo4j only.

## Decision

**Placement.** Code intelligence is a module of the knowledge engine (`nexus_knowledge.code`), because it reuses:

- the ingestion pipeline: Celery jobs on `knowledge.ingest` with retries, progress, dead letters, and the sweeper;
- object storage, embeddings, and Qdrant with mandatory tenant filters;
- the outbox.

Permissions are `repository:read` and `repository:manage`.

**Sources.**

| Source | Rules |
|---|---|
| Git URL | https only; host SSRF-checked at creation and again before each clone; private networks refused by default; redirects disabled. Shallow clone without hooks, credentials, LFS, or submodules, under a time and size limit. |
| Uploaded archive | zip or tar.gz up to 50 MiB. Extraction refuses absolute paths, `..`, links, devices, encrypted entries, and oversized or numerous files. |
| Bundled sample | `examples/banking-api`, copied into the image at `/opt/nexus/examples`. |

Each version is normalized into a snapshot:

- Excluded: `.git`, binaries, files over 1 MiB, vendored and build directories, and likely secrets (`.env*` except
  templates, keys, `.npmrc`, `.netrc`).
- Stored as a deterministic tar.gz in object storage, content-hashed per repository.
- An identical snapshot reuses the earlier analysis.

**Analysis.**

- **Parsing:** Tree-sitter 0.27, with one small extractor per language: Python, JavaScript, TypeScript (and TSX),
  and Java.
- **Entities:** files, modules, classes, functions and methods, endpoints, database models, tests, and dependencies.
  - Endpoints: Django and DRF, Flask, FastAPI, Express, and Spring.
  - Models: Django, SQLAlchemy, JPA, and TypeORM.
  - Manifests: pip, `pyproject.toml`, npm, Maven, and Gradle.
- **Edges:** IMPORTS, CONTAINS, CALLS, EXTENDS, IMPLEMENTS, EXPOSES, REFERENCES, TESTS, and DEPENDS_ON. Each edge
  carries a provenance, a confidence, and the line it was found on:
  - `static`: resolved from syntax and imports.
  - `inferred`: name-based guesses, with confidence of 0.6 or less and at most three candidates. TESTS edges are
    always inferred.
- **Limitations** are returned by the summary endpoint: dynamic dispatch, path aliases, overloads, cross-file router
  prefixes, and frameworks outside the list. Dead code is reported only as candidates.

**Storage.** PostgreSQL is the source of truth for the code graph in every profile. It holds files (including their
text, which serves file views and search snippets), symbols, edges, and dependencies, per version. A version moves
through `pending → processing → ready | failed`. The repository tracks its latest version (any status) and its
current one (the newest ready). Older versions stay readable until the repository is deleted.

**Search.** One chunk per symbol, plus file chunks for small files, is embedded with the knowledge engine's embedder
into a Qdrant collection per embedding model. Searches carry organization, workspace, repository, and version
filters, and every hit is re-checked in PostgreSQL.

**API.** Endpoints under `/api/v1/knowledge/repositories` cover:

- create (JSON or multipart), list, get, delete, sync, and versions;
- tree, files, symbols;
- graph: file level, or symbol level around a focus, with a depth of 1–3 and at most 500 nodes;
- impact: static and inferred dependents, plus affected files, tests, and endpoints;
- search and summary;
- archive: the exact snapshot the analysis saw, used by the sandbox runner (ADR-0030).

**Neo4j.** A Neo4j projection for graph exploration (CODE-003) is deferred to the enterprise profile in Phase 7. It
will be derived from these tables and rebuildable.

## Alternatives

- **A separate code-intelligence service:** another deployment unit that would duplicate storage, embeddings, jobs,
  and tenant filters.
- **Neo4j as the source of truth:** not part of the core profile, and graph writes would need distributed
  consistency with the ingestion state.
- **Language servers (LSP) for precise resolution:** much more accurate for calls, but each language needs a
  runtime and project setup. Tree-sitter is fast and uniform; provenance makes the uncertainty explicit.
- **Embedding whole files only:** simpler, but symbol chunks give better search results and precise locations.

## Consequences

- Agents get factual structure (endpoints, models, tests, impact), and every relationship says whether it was
  verified.
- Analysis cost grows with repository size. The limits bound memory and time, and the worker's `/tmp` (tmpfs)
  holds clones.

## Trade-offs

- **Call graph:** static call resolution is deliberately conservative, so ambiguous calls appear only as inferred
  edges.
- **Git sources:** DNS rebinding between the host check and the clone remains possible, as with the gateway.
- **Search model:** code search uses the general-purpose MiniLM embedder; a code-specific model can be configured
  later.

## Current implementation status

Implemented in Phase 6: `services/knowledge-engine/src/nexus_knowledge/code/`, `api/repositories.py`, and migration
0002. Knowledge engine tests: 134 passed, 2 opt-in skipped, 92% coverage. They cover:

- fixtures in every language and framework above;
- safe extraction and SSRF rules;
- a real shallow clone from a local repository;
- end-to-end indexing, all endpoints, and deduplication and sync;
- isolation, including the Qdrant filters;
- the real sample: 4 models, 5 endpoints, 34 tests.
