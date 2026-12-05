# ADR-0017: Budget reservations with pessimistic locking

- Status: Accepted
- Date: 2026-12-05

## Context

Organizations and individual users need spending limits that hold under concurrency: twenty simultaneous
requests must not each see "budget available" and overspend together (LLM-007, DIST-008). The actual cost of a
request is only known after the provider responds, and requests can fail or be abandoned mid-stream.

## Decision

- **Model:** `budgets` (organization or user scope; daily, monthly, or total period; limit in USD) and
  `budget_periods` (running `spent_usd` and `reserved_usd` for one budget and period start), plus
  `budget_reservations` per request and period.
- **Reserve before calling:** estimate the maximum cost (prompt tokens × input price + `max_tokens` × output
  price). In one transaction, insert missing period rows (`INSERT … ON CONFLICT DO NOTHING`), lock all
  applicable period rows with `SELECT … FOR UPDATE` **ordered by budget ID** (no deadlocks), reject with
  `402 budget_exceeded` if any budget lacks room, otherwise increase `reserved_usd` and record reservations.
- **Settle or release:** on success, the actual cost is added to `spent_usd` and the reservation removed from
  `reserved_usd` (status `settled`); on failure or fallback to another model, the reservation is released.
  Streams settle in a shielded `finally`, including client disconnects.
- **Compensation:** a background sweeper releases reservations older than
  `NEXUS_GATEWAY_RESERVATION_TTL_SECONDS` (default 15 minutes) left by crashed processes.
- **Free requests** (zero estimated cost, for example local models without configured estimates) reserve
  nothing.
- **Operational estimates count.** When an administrator prices a local model with an operational estimate,
  that estimate is reserved and spent like a provider price, so budgets can also cap self-hosted capacity.
  Usage reports still keep provider charges (`cost_usd`) and estimates (`estimated_cost_usd`) apart.
- Correctness relies on PostgreSQL row locks and constraints (`spent_usd >= 0`, `reserved_usd >= 0`), never on
  Redis.

## Alternatives

- **Optimistic concurrency with version columns:** retries under contention and still needs a reservation
  concept for in-flight requests.
- **Atomic counters in Redis:** fast, but not durable or transactional with usage records (rejected by
  ADR-0007).
- **Post-hoc accounting only:** cannot reject a request before money is spent.

## Consequences

- Budget enforcement happens before any provider call (verified by tests that assert the provider was never
  invoked) and is audited (`llm.request.denied`).
- Requests against the same budget serialize briefly on the period row; the lock is held only for the
  reservation and settlement transactions, never during the provider call.

## Trade-offs

- Estimates use `max_tokens`, so reservations are conservative; actual spend can slightly exceed a limit when
  providers report more input tokens than estimated.
- User-scoped budgets reference user IDs from the control plane without validating membership in the gateway
  (harmless for non-members; validation via the internal API is a possible improvement).

## Current implementation status

Implemented in Phase 2 (`services/llm-gateway/src/nexus_gateway/budgets.py`). A test runs twenty concurrent
reservations of 0.10 USD against a 1.00 USD budget on real PostgreSQL and asserts that exactly ten succeed.
