# ADR-0037: Kafka domain events, idempotent consumers, and dead letters

- Status: Accepted
- Date: 2026-12-07

## Context

The distributed-systems requirements:

- DIST-002: transactional outbox for domain events.
- DIST-003: a versioned event envelope.
- DIST-006: dead letters with authorized replay.

ADR-0006 gives durable domain events to Kafka and background jobs to RabbitMQ. Phase 8's first consumer is the
workflow worker: it must deliver approval decisions to waiting processes without polling every approval, exactly
once in effect.

Phase 8 acceptance criterion 2: outbox events are published at least once and consumed exactly once in effect.

## Decision

**Producing.** The control plane writes `DomainEvent` rows (`nexus_control.events`) in the same transaction as the
state change:

- `approvals.services._transition` is the single place where an approval reaches a final state (approved, rejected,
  changes requested, expired, cancelled). It enqueues `approval.decided`.
- Topic `nexus.approvals.v1`, key = approval ID, so the events of one approval stay ordered within a partition.
- Events are written only when `NEXUS_KAFKA_BOOTSTRAP` is set (enterprise profile). Without Kafka nothing would
  consume them, and the workflow worker reconciles approvals by polling instead.

**Envelope (DIST-003):** as specified in [event contracts](../architecture/event-contracts.md):

- `event_id` (UUIDv7, also the outbox row ID), `event_type`, `schema_version`, `occurred_at`;
- `organization_id`, `workspace_id`, `correlation_id`, `causation_id`, `producer`;
- `subject` {type, id} and `payload`.

**Relaying.** `manage.py relay_domain_events` (Compose service `domain-event-relay`):

- locks due rows with `SKIP LOCKED`, oldest first;
- produces them with confluent-kafka (`enable.idempotence`, `acks=all`), waits for delivery, then marks them
  published in the same database transaction;
- backs off exponentially per event on failure;
- may republish after a crash between delivery and commit (at least once).

**Consuming.** The workflow worker (`nexus_workflows/events.py`, aiokafka, group `nexus-workflow-worker`, manual
commits):

1. Malformed events, unknown types, and unsupported schema versions are dead-lettered immediately.
2. An event whose ID is in `processed_events` is acknowledged without effect (redelivery).
3. Otherwise the event is applied: the decision is correlated into the waiting Flowable message event. The pending
   approval's state machine makes correlation itself idempotent.
4. The event ID is then recorded and the offset committed.
5. Failures are retried with backoff, up to `NEXUS_WORKFLOWS_KAFKA_MAX_ATTEMPTS` (default 5). This includes a process
   that is active but not yet at its message event.
6. After the last attempt, the event is stored in `dead_letters` with its reason and every attempt, and the offset is
   committed so the partition keeps moving.
7. Decisions of approvals that are not workflow approvals (agents, hub tools) are acknowledged without effect.

**Dead-letter API.** On the worker, `/api/v1/workflow-dead-letters` (routed by the edge):

- Listing, replaying, and discarding need `workflow:manage` in the letter's workspace. Letters of other workspaces
  are not visible (404). Malformed events without a workspace are visible to operators only, in the database.
- Replay applies the stored event once. If the event was processed in the meantime, the letter is discarded instead.
  A failed replay keeps the letter open and records the attempt.
- Replays and discards are audited through the worker's outbox (ADR-0014).

## Alternatives

- **Debezium change data capture:** no application outbox code, but another heavy component (Kafka Connect) and a
  coupling to the table layout.
- **Publishing directly in the request transaction:** loses events when the broker is down, or publishes events for
  rolled-back transactions.
- **Kafka transactions / exactly-once semantics end to end:** the consumer's effect lands in Flowable and PostgreSQL,
  not in Kafka, so processed-event records are needed anyway.
- **Only polling approvals:** simpler, but every pending approval costs a request per sweep. The sweep stays as the
  reconciliation path and as the core-profile path.

## Consequences

- Approval decisions reach waiting workflows within about a second, without per-approval polling.
- The same envelope, outbox, and processed-event pattern is ready for further event types and consumers.

## Trade-offs

- The broker runs as a single node with PLAINTEXT on the internal network only, without authentication. This is
  development only; production needs SASL/TLS and replication (documented in operations).
- The relay delivers in batches of up to 100 events. A batch with one unconfirmed message is retried as a whole;
  consumers deduplicate.

## Current implementation status

Implemented in Phase 8:

- Control plane `nexus_control/events/` (model, migration, enqueue, relay, management command); the approval
  transition hook.
- Worker `events.py` (parse, handle, consume, replay, resolve) and the dead-letter API in `main.py`.
- Compose services `kafka` (apache/kafka 4.4.0, KRaft), `kafka-init` (topic `nexus.approvals.v1`, 3 partitions),
  and `domain-event-relay`.

Tests: `test_domain_events.py` (control plane; the producer is faked at its boundary) and the worker's
`test_events.py`. The live relay → Kafka → worker path is recorded in TASKS.md.
