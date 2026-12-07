# RAG evaluation benchmark (synthetic)

A small, reproducible retrieval-augmented generation (RAG) benchmark for NexusAI. It contains ten policy,
standard, and runbook documents for **NexusAI Demo Bank** and 30 labeled questions about them. It is used by
`scripts/rag_eval.py` and by tests that compare NexusAI's retrieval strategies.

**All content is synthetic.** NexusAI Demo Bank is a fictional bank, and the documents were written for
NexusAI demonstrations and tests. They describe no real organization, person, product, or regulator. People
appear only as roles (for example "Chief Risk Officer"), and the only external terms are generic ones such
as KYC, AML, MFA, SAST, OAuth 2.0, and TLS. The first line of every document states that it is synthetic
demonstration content.

## Layout

| Path | Contents |
|---|---|
| `corpus/` | Ten Markdown documents (500 to 1,200 words each, `#`/`##` headings) |
| `dataset.jsonl` | 30 evaluation items, one JSON object per line |
| `validate.py` | Standard-library consistency check for the corpus and the dataset |

## Corpus

| Document | Topic |
|---|---|
| `transaction-limits-policy.md` | Daily limits per segment, caps, self-service limit changes, audit, monitoring |
| `customer-identity-verification-standard.md` | KYC checks, beneficial owners, re-verification periods, screening escalation |
| `anti-money-laundering-procedure.md` | AML monitoring rules, alert triage, investigations, suspicious activity reports |
| `authentication-and-password-standard.md` | Passwords, MFA, login attempt limits and lockout, session timeouts, privileged access |
| `api-security-guidelines.md` | Controls `API-SEC-001` to `API-SEC-012`: tokens, rate limits, validation, headers |
| `incident-response-runbook.md` | Severity levels `SEV-1` to `SEV-4`, on-call, roles, post-incident review |
| `data-retention-and-deletion-policy.md` | Retention period per record type, deletion, legal hold |
| `change-management-procedure.md` | Standard, normal, and emergency changes, Change Advisory Board (CAB), change freeze |
| `vendor-risk-management-policy.md` | Vendor tiers, onboarding approval, reassessment cadence, incident notification |
| `secure-software-development-standard.md` | Controls `SSD-01` to `SSD-12`: code review, SAST, dependency scanning, secrets, releases |

The corpus is designed so that retrieval strategies behave differently on it:

- **Overlapping vocabulary.** "Limit" appears as a transaction limit, an API rate limit, a login attempt
  limit, and a request size limit; "approval" appears in limit changes, change management, vendor
  onboarding, and release approval; retention periods, review cycles, and durations such as "12 months",
  "24 hours", or "5 business days" recur across documents with different meanings. Naive keyword or vector
  matching can therefore pick the wrong document.
- **Shared named entities.** Roles and bodies such as the Chief Risk Officer, the Security Operations
  Center (SOC), the Change Advisory Board (CAB), the Financial Crimes Unit, and the Money Laundering
  Reporting Officer (MLRO) appear in several documents, so an entity co-occurrence graph links them.
- **Cross-references.** Documents refer to each other by name (for example, the transaction limits policy
  classifies limit change audit events under the Data Retention and Deletion Policy), and some answers need
  a fact from each side of such a reference.
- **Exact identifiers.** Control IDs (`API-SEC-007`, `SSD-09`), monitoring rules (`ST-03`, `AML-R-12`),
  form numbers (`KYC-02`, `DR-05`, `VRM-01`), error codes (`daily_limit_exceeded`, `AUTH-E-423`), and header
  names (`Idempotency-Key`, `Retry-After`) are easy for lexical search and harder for embeddings.
- **Distinctive facts.** Every fact that a question asks about appears verbatim only in the documents
  labeled relevant for that question.

## Dataset format

`dataset.jsonl` is UTF-8 JSON Lines. Each line is one object with exactly these fields:

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Unique item id, `q01` to `q30` |
| `question` | string | The question posed to the system |
| `expected_answer` | string | Short reference answer (one or two sentences); `INSUFFICIENT_EVIDENCE` for unanswerable items |
| `relevant_documents` | list of strings | Corpus file names (for example `transaction-limits-policy.md`) that contain the answer; empty for unanswerable items |
| `expected_evidence` | list of strings | Passages of 10 to 120 characters that occur verbatim in at least one relevant document; empty for unanswerable items |
| `metadata` | object | Exactly `type` (`factual`, `paraphrase`, `lexical`, `multi_hop`, `unanswerable`) and `difficulty` (`easy`, `medium`, `hard`) |

Example:

```json
{"id": "q07", "question": "How long are application logs retained?", "expected_answer": "90 days.", "relevant_documents": ["data-retention-and-deletion-policy.md"], "expected_evidence": ["Application logs are retained for 90 days"], "metadata": {"type": "factual", "difficulty": "easy"}}
```

## Item types

| Type | Items | What it exercises |
|---|---|---|
| `factual` | 10 | Direct questions whose wording is close to the document. A baseline every strategy should handle. |
| `paraphrase` | 6 | Questions worded very differently from the document ("signs me out" for "inactivity", "lawsuit" for "litigation"). Favors dense retrieval over pure keyword matching. |
| `lexical` | 5 | Questions about an exact identifier such as `ST-03` or `DR-05`. Favors BM25 and hybrid retrieval. |
| `multi_hop` | 6 | Two relevant documents, with evidence from both: one document maps the question to a concept (for example "a leaked secret is a SEV-2 incident") and the other holds the answer (the SEV-2 timeline). Favors multi-query, fusion, and graph-based retrieval. |
| `unanswerable` | 3 | The corpus does not contain the answer, although related documents exist. Tests whether a strategy abstains instead of answering from loosely related context. |

The mix exists to separate dense, lexical, fusion, and graph strategies: a single aggregate score hides
the trade-offs, so results are meant to be reported per item type as well as overall.

## How the labels are meant to be used

- **Relevance labels** (`relevant_documents`) are binary and at document level. Retrieved chunks are mapped
  to the file name of their source document before computing Precision@K, Recall@K, MRR, and NDCG@K.
- **Evidence labels** (`expected_evidence`) support evidence recall (the share of evidence strings present
  in the retrieved context) and citation checks (whether the passages an answer cites come from relevant
  documents and contain the evidence). Matching is done after collapsing whitespace and case folding, so
  Markdown line wrapping does not matter. An evidence string marks where the answer is stated; it is not
  the full answer.
- **Unanswerable items** have no relevant documents, so document-level retrieval metrics are undefined for
  them. The expected behavior is to answer `INSUFFICIENT_EVIDENCE`.
- **Expected answers** are short reference answers for answer-level grading or human review; they are not
  meant for exact string comparison.

## Policy knowledge base for the Agentic SDLC demonstration

The corpus doubles as the policy knowledge base for the Agentic SDLC demonstration (DEMO-001), in which
agents implement the daily-limit change requested in
[`../banking-api/docs/requirements/daily-limit-update.md`](../banking-api/docs/requirements/daily-limit-update.md).
`transaction-limits-policy.md` is consistent with that requirement and with the sample's current behavior:
default limits of 1,500.00 EUR (personal) and 5,000.00 EUR (business), caps of 10,000.00 EUR and 25,000.00
EUR with an absolute maximum of 25,000.00 EUR, the `daily_limit_above_cap` error without clamping, `404`
for other customers' accounts, `daily_limit` as the only changeable field, and the
`account.daily_limit.updated` audit event with previous and new values. If either document changes, keep
the other in step.

## Validation

`validate.py` needs only the Python 3.13 standard library. Run it from the repository root:

```bash
uv run python examples/rag-benchmark/validate.py
```

It checks that every corpus document has a kebab-case file name, 500 to 1,200 words, a Markdown heading,
and the synthetic-content notice on its first line; that every dataset line parses and has exactly the
required fields and allowed metadata values; that ids are unique; that every relevant document exists; that
every evidence string is 10 to 120 characters long and occurs in at least one relevant document (after
whitespace collapsing and case folding) and that every relevant document is supported by evidence; that
multi-hop items name at least two documents; that unanswerable items have empty labels; and that the type
counts match the mix above. It exits with status 0 when the benchmark is valid and with status 1 and a list
of problems otherwise.

When you add or change items, keep the evidence verbatim, keep each asked-about fact in the labeled
documents only, and update `EXPECTED_TYPE_COUNTS` in `validate.py` if the mix changes.
