# ADR-0025: Agent memory: short-term state and approved long-term memory

- Status: Accepted
- Date: 2026-12-06

## Context

Agents need the context of their current task (short-term memory). They also benefit from facts learned in
earlier executions, such as preferences, insights, and summaries (MEM-001 to MEM-004). Long-term memory can
leak personal data across users, can be poisoned by a manipulated execution, and must be inspectable,
exportable, and deletable.

## Decision

- **Short-term memory** is the execution's LangGraph state (messages, iterations), persisted in checkpoints
  (ADR-0023). It lives and dies with the execution and is not shared.
- **Long-term memory** is `memory_records` in `nexus_agents`.
  - Each record has a kind (`preference`, `insight`, `summary`, or `knowledge`) and a scope: `workspace`, or
    `user` (visible only to that user).
  - Each record has a status (`pending`, `approved`, or `rejected`), a source (`agent` or `user`), the source
    execution, and an optional expiry.
- **Approval before use (MEM-004):** an agent can only *propose* memory through `propose_memory`. The
  proposal is stored as `pending` and has no effect until a person with `memory:manage` approves it. Memory
  that people add directly is approved by definition. Reviews are audited.
- **No personal data:**
  - Proposals and workspace-scoped additions are refused when they contain an email address, phone number,
    IBAN, or card number. User-scoped memory may contain the user's own details.
  - Detection uses regular expressions and is a guard, not a guarantee. Reviewers remain responsible.
- **Recall:** `recall_memory` and the optional `memory.recall_at_start` setting read only approved,
  unexpired memories of the workspace and of the requesting user.
  - Matching uses PostgreSQL full-text search (`simple` configuration, generated `tsvector`, GIN index).
  - Results are ranked by `ts_rank`, then recency.
  - Recalled memory is placed in the prompt as data, not instructions.
- **Deduplication:** a unique hash of normalized content per workspace, scope, and user. Identical proposals
  or additions return the existing record.
- **Inspection and control:** list with filters and search, review, delete, and export as JSON. All of these
  are workspace-scoped and permission-checked (`memory:read`, `memory:manage`). Expired memories are purged
  by the sweeper.

## Alternatives

- **Vector memory in Qdrant:** better semantic recall, but memory is small, must be strongly consistent with
  approvals and deletions, and lexical search is enough for short facts. Embedding-based recall can be added
  later as a derived index.
- **Automatic memory without approval:** faster learning, but a single manipulated execution could poison
  every later one.
- **Memory inside checkpoints only:** no sharing between executions and no review.

## Consequences

- An agent cannot change what other executions believe without a human decision.
- Deleting or rejecting a memory takes effect for the next model call. There is no derived copy to clean up.

## Trade-offs

- Full-text search misses paraphrases. The `simple` configuration avoids language-specific stemming, which
  suits mixed-language workspaces but finds fewer inflected forms.
- The review queue adds work for people. Pending proposals are cheap to ignore and never used.

## Current implementation status

Implemented in Phase 4: `nexus_agents/tools.py` (proposals and recall), `api/memory.py`, and `main.py`
(expiry purge). Tests cover approval before recall, personal data refusal, deduplication, scope isolation
between colleagues, export, expiry and purge, permissions, and cross-tenant access.
