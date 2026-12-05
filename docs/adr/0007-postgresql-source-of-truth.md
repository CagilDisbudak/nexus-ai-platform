# ADR-0007: PostgreSQL as the transactional source of truth, one database per owning service

- Status: Accepted
- Date: 2026-12-05

## Context

The platform stores identity, tenancy, budgets, approvals, executions, documents, and audit records that
require transactions, constraints, and point-in-time recovery. It also uses Qdrant, Elasticsearch, Neo4j,
Redis, and Kafka, each of which could tempt teams to treat it as a primary store.

## Decision

- **PostgreSQL is the source of truth** for all business state. Qdrant, Elasticsearch, Neo4j, Redis, and
  Kafka hold derived or ephemeral data that can be rebuilt from PostgreSQL (and object storage for blobs).
- **One database per owning deployment unit** (`nexus_control`, `nexus_gateway`, `nexus_knowledge`,
  `nexus_agents`, `nexus_integrations`, `flowable`, ...), each with its own login role granted privileges only
  on its own database. Locally they share one PostgreSQL server; production may split them.
- No service writes to another service's database. Cross-service data flows through APIs or events.
- Correctness-critical guarantees (uniqueness, idempotency, budget limits, approval state) are enforced with
  constraints, transactions, and row locks — never with Redis alone.

## Alternatives

- **Shared database for all services:** simpler joins, but hidden coupling and unsafe concurrent schema
  evolution.
- **Polyglot sources of truth (e.g., vectors only in Qdrant):** loses transactional guarantees and makes
  re-indexing or model migration impossible without data loss.

## Consequences

- Indexes can be dropped and rebuilt (for example after an embedding model change).
- Backups and recovery focus on PostgreSQL and object storage.

## Trade-offs

- Cross-service queries require APIs or read models; reporting is eventually consistent.
- Storage duplication between PostgreSQL and derived indexes is accepted.

## Current implementation status

Phase 1 provisions `nexus_control` with a dedicated role through an idempotent provisioning step in Docker
Compose. Additional databases are added by the phases that introduce their owners.
