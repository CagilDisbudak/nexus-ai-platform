> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Transaction Limits Policy

- Document ID: NDB-POL-014
- Owner: Chief Risk Officer
- Version: 3.2, effective 2026-09-01
- Applies to: the Banking API, online banking, and the branch channel of NexusAI Demo Bank

## 1. Purpose and scope

This policy defines the daily transaction limits that protect customers and NexusAI Demo Bank against
unauthorized or mistaken outgoing payments. It covers the default limit of each customer segment, the caps
that bound customer changes, how limit changes are approved and recorded, and how limit activity is
monitored. It applies to every current account held by personal and business customers.

Two other kinds of limit are out of scope and must not be confused with transaction limits: request rate
limits for API clients are defined in the API Security Guidelines, and login attempt limits are defined in
the Authentication and Password Standard.

## 2. Definitions

- Daily limit: the maximum total amount of debits that may be posted to one account during one calendar day.
- Used today: the sum of all debits posted to the account during the current calendar day.
- Remaining: the daily limit minus used today, never reported below 0.00.
- Calendar day: the day in Coordinated Universal Time (UTC), from 00:00:00 to 23:59:59.
- Cap: the highest daily limit that may be configured for an account of a given segment.

All amounts in this policy are in EUR with two decimal places.

## 3. Customer segments and default limits

The segment of an account follows its account type, which is recorded in the `is_business` flag.

| Segment | Account type | Default daily limit | Cap |
|---|---|---|---|
| Personal | `is_business = false` | 1,500.00 EUR | 10,000.00 EUR |
| Business | `is_business = true` | 5,000.00 EUR | 25,000.00 EUR |

New personal accounts receive a default daily limit of 1,500.00 EUR, and new business accounts receive a
default daily limit of 5,000.00 EUR. No account may ever exceed the absolute maximum of 25,000.00 EUR,
whatever its segment. There is no exception process above the absolute maximum; neither the Chief Risk
Officer nor any committee can grant one.

## 4. How debits are checked

A debit is rejected when the debits already posted today plus the new amount would exceed the account's
daily limit. Reaching the limit exactly is allowed. A debit is also rejected when it exceeds the available
balance. Credits never count against the daily limit.

The Banking API does not apply a separate per-transaction limit: a single debit is bounded only by the
remaining daily limit and the available balance. Branch-initiated outgoing transfers of 15,000.00 EUR or
more additionally require dual authorization by two Branch Operations Supervisors before release.

A debit rejected because of the limit returns the error code `daily_limit_exceeded`; a debit rejected
because of the balance returns `insufficient_funds`. A rejected debit changes no balance and posts no
transaction.

## 5. Customer-initiated limit changes

Customers may raise or lower the daily limit of their own accounts through the self-service endpoint
`PATCH /api/accounts/{id}/daily-limit/`. The following rules are mandatory:

1. Identification and ownership. The caller is identified by the channel's authentication mechanism; in
   the demonstration Banking API this is the `X-Customer-Id` header, and a missing or invalid identity
   returns HTTP 401. The caller may only change accounts that belong to them. An account that belongs to
   another customer, or does not exist, is answered with HTTP 404, never 403, so that account existence is
   not disclosed.
2. Validation. The new `daily_limit` must be a decimal number greater than 0.00 with at most two decimal
   places. Non-numeric strings, NaN, infinities, zero, and negative values are rejected with HTTP 400.
3. Caps. A personal account may be set to at most 10,000.00 EUR and a business account to at most
   25,000.00 EUR. Reaching the cap exactly is allowed. A value above the cap is rejected with HTTP 400 and
   the error code `daily_limit_above_cap`; the value is never silently clamped to the cap.
4. Only the limit changes. The endpoint accepts the `daily_limit` field only. Balance, currency, account
   type, and ownership cannot be changed through it or through any other endpoint.
5. Lowering below usage. A customer may lower the limit below the amount already used today. Remaining is
   then reported as 0.00, and further debits that day are rejected under section 4.
6. Serialization. A limit change and a debit on the same account must never interleave; the account row is
   locked for the duration of the change.

A successful change returns HTTP 200 with the same `daily_limit`, `used_today`, and `remaining` fields as
the read endpoint, reflecting the new limit. Self-service changes within the cap need no staff approval,
because the cap itself is the control. Requests above the cap are rejected, and staff cannot override the
rejection.

## 6. Changing the caps and defaults

The default limits and the caps are policy parameters. A change to any cap value or default limit
requires written approval by the Chief Risk Officer and is implemented as a normal change under the Change
Management Procedure. Such a change is never handled as a standard change or an emergency change, and it is
reviewed by the Change Advisory Board (CAB) before deployment. The code that enforces limits is subject to
the review rules of the Secure Software Development Standard.

## 7. Audit

Every successful limit change records one audit event in the same database transaction as the change
itself. The event uses the action `account.daily_limit.updated`, the actor `customer:<id>`, the affected
account, and details holding the previous and the new limit as strings, for example
`{"previous": "1500.00", "new": "2500.00"}`. Rejected requests change nothing and write no audit event.

Limit change audit events are classified as security audit records under the Data Retention and Deletion
Policy. Audit events are append-only and may not be edited or deleted by application code.

## 8. Monitoring

The transaction monitoring system reviews limit activity after the fact; it never blocks a customer's
change. A daily limit that is raised by more than 200 percent within 24 hours is reported to the Financial
Crimes Unit under monitoring rule AML-R-12. Accounts with five or more debits rejected with
`daily_limit_exceeded` in one calendar day are listed in the weekly limits report to the Chief Risk
Officer.

## 9. Roles

- Chief Risk Officer: owns this policy, approves changes to caps and defaults, and receives the weekly
  limits report.
- Financial Crimes Unit: investigates limit activity reported under rule AML-R-12.
- Change Advisory Board (CAB): reviews the normal changes that implement new caps or defaults.
- Branch Operations Supervisors: perform the dual authorization of large branch transfers.

## 10. Review

The Chief Risk Officer reviews this policy every 12 months, or earlier after a material incident involving
transaction limits.
