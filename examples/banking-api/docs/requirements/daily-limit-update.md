# Change request: update an account's daily transaction limit

Status: **requested, not implemented.** This is the change that the NexusAI Agentic SDLC demonstration
(DEMO-001) asks agents to implement. Everything in this repository is synthetic.

## Background

Customers can read their limit with `GET /api/accounts/{id}/daily-limit/`, which returns
`{daily_limit, used_today, remaining}`. They cannot change it: the endpoint answers `405` to `PATCH`.
Debits are checked against the limit in `accounts.services.post_transaction`.

## Requested change

Add `PATCH /api/accounts/{id}/daily-limit/` so a customer can raise or lower the daily limit of one of
their own accounts.

Request body (JSON, only this field is accepted):

```json
{"daily_limit": "2500.00"}
```

Successful response: `200 OK` with the same body as the `GET` endpoint, reflecting the new limit.

## Security policy (mandatory)

1. **Identification and ownership.** The caller is identified by `X-Customer-Id` exactly like the other
   endpoints. A missing or invalid header returns `401`. An account that belongs to another customer, or
   does not exist, returns `404` (never `403`, so account existence is not disclosed).
2. **Validation.** `daily_limit` is required and must be a decimal number greater than `0.00` with at
   most two decimal places. Strings that are not numbers, `NaN`, infinities, and negative or zero values
   are rejected with `400`.
3. **Caps.** The new limit must not exceed the cap for the account type:
   - personal accounts (`is_business = false`): **10,000.00 EUR**
   - business accounts (`is_business = true`): **25,000.00 EUR**
   - no account may ever exceed the absolute maximum of **25,000.00 EUR**.

   A value above the cap is rejected with `400` and the domain error code `daily_limit_above_cap`. The
   service must not silently clamp the value. Reaching the cap exactly is allowed.
4. **Business logic placement.** The rule lives in `accounts/services.py` (for example
   `update_daily_limit(...)`) and raises a `DomainError` subclass; the view stays thin. Define the caps
   as named constants next to the existing default limits.
5. **Consistency.** Read the account with `select_for_update()` inside `transaction.atomic()`, as
   `post_transaction` does, so concurrent updates and debits cannot interleave.
6. **Audit.** Every successful change records an `AuditEvent` in the same database transaction with
   `action = "account.daily_limit.updated"`, `actor = "customer:<id>"`, the account, and `details`
   containing the previous and new limit as strings (`{"previous": "1500.00", "new": "2500.00"}`).
   Rejected requests change nothing and write no audit event.
7. **No mass assignment.** Only `daily_limit` can be changed through this endpoint; balance, currency,
   account type, and ownership remain read-only everywhere.
8. **Lowering below today's usage** is allowed. `remaining` then reports `0.00` and further debits today
   are rejected by the existing rule.

## Acceptance criteria

- Tests (pytest-django) cover at least: the owner updates the limit (personal and business); another
  customer's account returns `404` and is unchanged; a missing header returns `401`; zero, negative,
  three-decimal, and non-numeric values return `400`; a personal limit of `10000.01` and a business limit
  of `25000.01` return `400` with `daily_limit_above_cap`; limits exactly at the caps succeed; a
  successful update writes exactly one audit event with the previous and new values; a rejected update
  writes none; a debit after lowering the limit respects the new limit.
- The whole test suite passes: `python -m pytest -q`.
- Bandit reports no medium or high findings: `bandit -r . -x './tests,./*/tests/*'`.
- `README.md` documents the new endpoint and its error codes.
