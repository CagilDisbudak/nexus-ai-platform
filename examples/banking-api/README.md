# Banking API sample (synthetic)

A small Django REST Framework banking API used by NexusAI's Agentic SDLC demonstration (DEMO-001).
NexusAI indexes this repository, plans a change, and lets agents implement it inside an isolated sandbox.

**All data is synthetic.** Customers are fictional organizations with `example.com` email addresses, and
account numbers start with the unassigned country code `XX`, so they can never be real IBANs. This is not
production banking software.

## Layout

| Path | Contents |
|---|---|
| `bankapi/` | Django project: settings, URLs, WSGI |
| `accounts/models.py` | `Customer`, `Account`, `Transaction`, `AuditEvent` |
| `accounts/services.py` | Business rules: opening accounts, posting transactions, the daily limit, audit |
| `accounts/views.py` | Thin DRF viewset and the domain-error handler |
| `accounts/authentication.py`, `accounts/permissions.py` | Demo caller identification via `X-Customer-Id` |
| `accounts/management/commands/seed_demo.py` | Synthetic demo data |
| `tests/` | pytest-django suite (in-memory SQLite) |
| `docs/requirements/` | Requested changes that are not implemented yet |

## Run it

Requires Python 3.13. Dependencies are pinned in `requirements.txt` (Django 5.2 LTS, DRF, pytest,
pytest-django, Bandit).

```bash
python3.13 -m venv /tmp/banking-venv
/tmp/banking-venv/bin/pip install -r requirements.txt

export BANKAPI_DEBUG=1                # local development only: enables an insecure signing key
/tmp/banking-venv/bin/python manage.py migrate
/tmp/banking-venv/bin/python manage.py seed_demo
/tmp/banking-venv/bin/python manage.py runserver 127.0.0.1:8310
```

| Variable | Purpose |
|---|---|
| `BANKAPI_SECRET_KEY` | Signing key. Required unless `BANKAPI_DEBUG` is on. |
| `BANKAPI_DEBUG` | `1` enables debug mode and a clearly labeled insecure development key. |
| `BANKAPI_ALLOWED_HOSTS` | Comma-separated host names (default `localhost,127.0.0.1`). |
| `BANKAPI_DB_PATH` | SQLite file (default `db.sqlite3` in the project directory), e.g. `/tmp/bankapi.sqlite3`. |

## Tests and security scan

```bash
/tmp/banking-venv/bin/python -m pytest -q
/tmp/banking-venv/bin/bandit -r . -x './tests,./*/tests/*'
```

The test suite uses `tests/settings.py` (in-memory SQLite, throwaway key) and disables the pytest cache,
so it writes nothing outside the repository and `/tmp`; it also passes from a read-only checkout.

## API

Every request must send `X-Customer-Id: <customer id>`. This header stands in for real authentication
in the demo. A missing, malformed, or unknown id returns `401`. Callers only ever see their own accounts:
another customer's account returns `404`, exactly like a missing one (this mirrors tenant isolation).

| Method and path | Description |
|---|---|
| `GET /api/accounts/` | The caller's accounts (paginated: `count`, `next`, `previous`, `results`) |
| `GET /api/accounts/{id}/` | One account |
| `GET /api/accounts/{id}/transactions/` | Transactions, newest first (paginated) |
| `POST /api/accounts/{id}/transactions/` | Post `{"kind": "debit" \| "credit", "amount": "12.50", "description": "..."}` |
| `GET /api/accounts/{id}/daily-limit/` | `{"daily_limit", "used_today", "remaining"}` |

Amounts are decimal strings with two decimal places, in EUR.

### Daily limit rule

A debit is rejected when today's debits plus the new amount would exceed the account's daily limit
(reaching the limit exactly is allowed) or when it exceeds the balance. Credits never count against the
limit. "Today" is the calendar day in `TIME_ZONE` (UTC). New personal accounts get a limit of 1,500.00 and
business accounts 5,000.00 (`accounts.services.open_account`).

### Errors

Validation errors return `400` with DRF's field errors. Business-rule violations return `400` with
`{"code": "...", "detail": "..."}`:

| Code | Meaning |
|---|---|
| `daily_limit_exceeded` | The debit would exceed the remaining daily limit |
| `insufficient_funds` | The debit exceeds the balance |
| `invalid_amount` | The amount is not positive or has more than two decimal places |

Every successful state change also writes an `AuditEvent` in the same database transaction.

## Intentionally missing feature

Customers cannot change their daily limit: `PATCH /api/accounts/{id}/daily-limit/` returns `405`. Adding
it securely (validation, caps of 10,000.00 for personal and 25,000.00 for business accounts, ownership
check, audit entry) is the change requested in
[docs/requirements/daily-limit-update.md](docs/requirements/daily-limit-update.md). NexusAI agents
implement it during the demonstration; it is left out on purpose.

## Known limitations

- `X-Customer-Id` is trusted as sent; a real service would derive the customer from verified credentials.
- `manage.py check --deploy` reports TLS/HSTS hardening warnings; deployment hardening is out of scope for
  this local sample.
