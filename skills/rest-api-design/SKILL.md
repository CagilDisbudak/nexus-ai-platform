---
name: rest-api-design
version: 1.0.0
description: Review or design REST APIs for resource modeling, error handling, pagination, idempotency, and security, following the organization's API conventions.
allowed_tools: [knowledge_search]
security_classification: internal
---
# REST API design

- Look up the organization's API conventions with `knowledge_search` before recommending anything.
- Model resources as nouns with stable identifiers; use the HTTP method semantics correctly.
- Errors follow RFC 9457 problem details with a stable machine-readable `code`.
- Collections paginate (cursor for append-only data, limit/offset for bounded sets) and document filters.
- Side-effecting commands accept an `Idempotency-Key`; a different payload with the same key returns 409.
- Every endpoint states its required permission and tenant scope; cross-tenant access returns 404.
- See `docs/checklist.md` in this skill for the review checklist.
