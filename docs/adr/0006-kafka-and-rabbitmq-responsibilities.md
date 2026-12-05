# ADR-0006: Separate responsibilities for Kafka and RabbitMQ

- Status: Accepted
- Date: 2026-12-05

## Context

The platform needs two different kinds of asynchronous communication:

1. **Domain events** (`document.indexed`, `approval.granted`, ...) that several components consume, that
   must be durable and replayable, and whose per-entity order matters.
2. **Background jobs** (document extraction, embeddings, repository indexing, scheduled evaluations,
   reports) that one worker pool should execute once, with retries, routing, and dead-lettering.

## Decision

- **Kafka** carries domain events only. Producers write events to a transactional outbox in their own
  database; a relay publishes them to versioned topics keyed by the aggregate ID (per-key ordering).
  Consumers are idempotent using processed-event records. Kafka is part of the **enterprise** profile.
- **RabbitMQ + Celery** execute background jobs only, with acknowledgements after completion, bounded
  retries with backoff, and dead-letter queues. RabbitMQ is part of the **core** profile from Phase 3.
- Redis is never used as a job broker or event log.

## Alternatives

- **Kafka for everything:** consumer-group semantics are a poor fit for per-task retries, priorities, and
  delayed redelivery.
- **RabbitMQ for everything:** no long-term, replayable log for event-driven read models and audits.
- **Redis Streams / Redis as Celery broker:** fewer moving parts, but weaker durability guarantees and it
  would blur Redis's role as a cache.

## Consequences

- Each broker is used for what it does best, and failure handling (DLQs) is designed per broker.
- In the core profile (no Kafka), the outbox relay dispatches events to registered handlers through Celery
  with the same envelope and idempotency rules (to be finalized in Phase 8).

## Trade-offs

- Two brokers to operate in the enterprise profile; justified by distinct semantics and documented here.

## Current implementation status

Planned: RabbitMQ/Celery in Phase 3, outbox and Kafka in Phase 8.
