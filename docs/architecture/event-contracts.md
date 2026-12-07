# Domain Event Contracts

Domain events communicate facts between deployment units ([ADR-0006](../adr/0006-kafka-and-rabbitmq-responsibilities.md)).
They are written to a transactional outbox in the producer's database in the same transaction as the state
change, then relayed to Kafka (enterprise profile) or to Celery-dispatched handlers (core profile).

**Status:** contract defined in Phase 0; producers and consumers are implemented from Phase 4 (outbox) and
Phase 8 (Kafka).

## Envelope (schema version 1)

Every event uses this envelope. Payload schemas are versioned per event type.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "urn:nexus:event-envelope:v1",
  "type": "object",
  "additionalProperties": false,
  "required": ["event_id", "event_type", "schema_version", "occurred_at", "organization_id",
               "correlation_id", "causation_id", "producer", "payload"],
  "properties": {
    "event_id":        { "type": "string", "format": "uuid", "description": "UUIDv7, unique per event; consumers deduplicate on it" },
    "event_type":      { "type": "string", "pattern": "^[a-z]+(\\.[a-z_]+)+$", "examples": ["document.indexed"] },
    "schema_version":  { "type": "integer", "minimum": 1, "description": "Version of the payload schema for this event_type" },
    "occurred_at":     { "type": "string", "format": "date-time", "description": "UTC time of the state change" },
    "organization_id": { "type": ["string", "null"], "format": "uuid", "description": "Owning tenant; null only for platform events" },
    "workspace_id":    { "type": ["string", "null"], "format": "uuid" },
    "correlation_id":  { "type": "string", "maxLength": 128, "description": "End-to-end request/execution correlation" },
    "causation_id":    { "type": ["string", "null"], "description": "event_id or request ID that directly caused this event" },
    "producer":        { "type": "string", "examples": ["control-plane", "knowledge-engine"] },
    "subject":         { "type": "object", "required": ["type", "id"],
                         "properties": { "type": { "type": "string" }, "id": { "type": "string" } },
                         "description": "Aggregate the event is about; its id is the partition key" },
    "payload":         { "type": "object", "description": "Event-type-specific data; never secrets or raw credentials" }
  }
}
```

## Rules

1. **Naming:** `<aggregate>.<past_tense_fact>` (for example `approval.granted`). Commands are not events.
2. **Versioning:** additive payload changes keep `schema_version`; breaking changes increment it, and
   producers publish both versions during a documented migration window. Schemas live in
   `packages/event-contracts` (created with the first producer) and are validated in CI.
3. **Topics:** one topic per aggregate family, versioned: `nexus.<aggregate>.v1` (for example
   `nexus.document.v1`).
4. **Partitioning and ordering:** the partition key is `subject.id`, so all events of one aggregate are
   ordered. No ordering is guaranteed across aggregates.
5. **Delivery:** at-least-once. Consumers record `(consumer_name, event_id)` in a `processed_event` table in
   the same transaction as their side effects, making processing idempotent.
6. **Security:** payloads contain identifiers and sanitized facts only — no secrets, credentials, raw
   prompts, or document content. Consumers re-check authorization when acting on behalf of a principal.
7. **Failure handling:** a consumer retries transient failures with backoff; poison messages go to
   `nexus.<aggregate>.v1.dlq` with failure reason and retry history, and can be replayed by authorized
   operators after validation (DIST-006).

## Event catalog

| Event type | Producer | Subject | Payload (summary) | Phase |
|---|---|---|---|---|
| `approval.decided` (topic `nexus.approvals.v1`, key = approval ID) | control-plane (outbox → `relay_domain_events`) | approval | approval_id, workspace_id, status (approved, rejected, changes_requested, expired, cancelled), comment, execution_id, tool, requesting_service | **Implemented (P8, ADR-0037)**; consumed by the workflow worker |
| `organization.created` | control-plane | organization | name, slug, created_by | P8 |
| `repository.connected` / `repository.indexed` | control-plane / knowledge-engine | repository | provider, default branch, index stats | P6 |
| `document.uploaded` | knowledge-engine | document | knowledge_base_id, version, content hash, media type | P3 (outbox) / P8 (Kafka) |
| `document.indexed` / `document.indexing_failed` | knowledge-engine | document | version, chunk count, embedding model / error class | P3 / P8 |
| `execution.submitted` / `completed` / `failed` / `cancelled` / `timed_out`, `execution.{cancel,pause,resume,retry}_requested` | agent-engine | execution | agent key and version, status, error code, token and cost totals | P4 (audit outbox) / P8 (Kafka) |
| `agent.created` / `updated` / `version_created` / `archived` / `defaults_installed`, `skill.created` / `version_created` / `installed` | agent-engine | agent or skill | key or name, version | P4 (audit outbox) |
| `agent.tool_invoked`, `authorization.denied` | agent-engine | tool invocation | tool, execution, outcome (no raw outputs) | P4 (audit outbox) |
| `memory.created` / `approved` / `rejected` / `deleted` | agent-engine | memory | kind, scope, source execution | P4 (audit outbox) |
| `delegation.issued` | control-plane | delegation | acting service, scopes, execution reference, expiry | P4 (audit) |
| `approval.requested` / `approved` / `rejected` / `changes_requested` / `expired` / `cancelled` / `consumed` | control-plane | approval | tool, risk category, action hash, requester, decider, comment | P5 (audit) / P8 (Kafka) |
| `integration.server_created` / `server_updated` / `server_deleted` / `tools_discovered` / `tool_updated` | mcp-hub | MCP server or tool | key, transport, added/changed/removed tools, policy before and after | P5 (audit outbox) |
| `tool.invoked` / `tool.failed` / `tool.denied` / `tool.approval_requested` | mcp-hub | tool invocation | tool, risk category, action hash, approval, execution, acting service, error code (no raw outputs) | P5 (audit outbox) / P8 (Kafka) |
| `service_account.*`, `invitation.created` / `revoked` / `accepted` | control-plane | service account or invitation | name, roles, key prefix / masked email | P5 (audit) |
| `repository.created` / `synced` / `deleted` / `indexed` / `indexing_failed` | knowledge-engine | repository | source type, version, stats / error code | P6 (audit outbox) / P8 (Kafka) |
| `sandbox.created` / `file_written` / `patch_applied` / `patch_rejected` / `command_run` / `destroyed` / `expired` | sandbox-runner | sandbox | execution, command, exit code, paths, sizes, hashes (no contents) | P6 (audit outbox) |
| `evaluation.dataset_created` / `dataset_updated` / `dataset_imported` / `dataset_deleted` | knowledge-engine | evaluation_dataset | name, items, source | P7 (audit outbox) |
| `evaluation.run_created` / `run_resumed` / `run_completed` / `run_failed` / `run_cancelled` / `run_deleted` | knowledge-engine | evaluation_run | dataset, strategies, knowledge bases, mode, judge model / results, errors, error code | P7 (audit outbox) |
| `workflow.started` / `completed` / `failed` | agent-engine or workflow-bridge | workflow execution | workflow version, status, duration | P8 |
| `approval.requested` / `granted` / `rejected` | control-plane | approval | action hash, tool, risk level, decided_by | P5 / P8 |
| `tool.execution.requested` / `completed` | mcp-hub | tool invocation | tool, risk category, outcome, duration (no raw outputs) | P5 / P8 |
| `evaluation.completed` | knowledge-engine | evaluation run | dataset, strategies, metric summary | P7 |
| `budget.threshold_reached` | llm-gateway | budget | scope, threshold, consumed, limit | P2 / P8 |
