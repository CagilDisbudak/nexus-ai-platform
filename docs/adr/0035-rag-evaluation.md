# ADR-0035: RAG evaluation

- Status: Accepted
- Date: 2026-12-07

## Context

The evaluation requirements:

- EVAL-002: datasets with questions, expected answers, relevant document references, and expected evidence.
- EVAL-003: deterministic metrics (Precision@K, Recall@K, MRR, NDCG, citation correctness) where labels exist;
  model-based metrics (answer relevance, faithfulness, context relevance) labeled as LLM-as-a-judge; latency, tokens,
  and cost.
- EVAL-004: CSV and JSON exports, reproducible scripts, sample benchmark datasets. Results are never invented.

Phase 7 acceptance requires comparing at least four strategies on a reproducible dataset, unit tests on
hand-computed examples, and exports that reproduce the displayed results.

## Decision

**Data.**

| Table | Holds |
|---|---|
| `evaluation_datasets`, `evaluation_items` | Workspace-scoped datasets and their ordered items |
| `evaluation_runs` | Dataset, knowledge bases, strategies, parameters, status, progress, the per-strategy summary, warnings, and the encrypted delegation |
| `evaluation_results` | One row per run, item, and strategy (unique) |

Each result stores:

- the labels it was scored against;
- the ranked passages with document IDs and texts;
- the answer, citations, deterministic metrics, and optional judge record;
- steps, latency, and model usage.

**Relevance labels.** Items name relevant documents by filename, title, or document ID. A run resolves them to the
documents of its knowledge bases when it is created. A reference that matches nothing stays a label
(`unresolved:<reference>`), so it lowers recall instead of disappearing, and it is reported as a run warning.

**Deterministic metrics.** Defined in `evaluation/metrics.py` and unit-tested on hand-computed examples. They are
document-level:

- The document ranking is the order in which documents first appear among the top-K passages.
- Precision@K = relevant documents in that ranking / K. Unfilled positions count as non-relevant, as in BEIR.
- Recall@K, reciprocal rank, and NDCG@K use binary gains, with IDCG over min(K, |relevant|).
- Evidence recall: expected evidence strings found in the top-K passages, after normalization.
- Citation correctness: citations that point to a relevant document or quote expected evidence.
- Metrics without labels are null, not zero. Summaries average the defined values and report how many there were.

**LLM-as-a-judge.** Optional, with a judge model chosen per run. There is one gateway call per result, at
temperature 0, and the reply is JSON:

| Metric | Computed as |
|---|---|
| Answer relevance | A 1–5 rating, scaled to 0–1 |
| Faithfulness | Supported claims / claims, checked against the cited passages |
| Context relevance | Relevant passages / retrieved passages |

Judge metrics carry the judge model and are shown separately as "LLM-as-a-judge". A simulated provider yields no
scores. An unusable reply leaves the metrics null with a warning.

**Execution.**

- Creating a run checks the dataset and the knowledge bases, then exchanges the caller's credential for a delegation
  token (ADR-0022). The scopes are `knowledge:query`, plus `model:invoke` when the answer mode, a strategy, or the
  judge needs a model. The token is stored with AES-256-GCM, bound to the run ID
  (`NEXUS_KNOWLEDGE_ENCRYPTION_KEY`), and the run is queued for the knowledge worker.
- The worker claims the run, re-validates the delegation with the control plane, and works through the missing
  (item, strategy) pairs. Each pair goes through the same `answer_with_strategy` as the query API and the playground,
  and is stored with `ON CONFLICT DO NOTHING`.
- Strategy failures become error results. A revoked or expired delegation fails the run.
- Cancellation is checked before every pair. A task stops after 20 minutes and continues in a new task, which keeps
  it under Celery's time limit.
- A stale run (dead worker) is re-queued by the sweeper. Resume (requester only, with a fresh delegation) continues a
  failed or cancelled run. Results are never duplicated.
- The delegation is deleted when the run ends.

**Exports.** JSON and CSV are serialized from the stored rows by the same functions and models as the API, so they
equal what the dashboard shows. The JSON contains the run configuration, dataset items, metric definitions, summary,
and every result. `scripts/rag_eval.py`:

| Command | Does |
|---|---|
| `setup` | Installs the bundled benchmark through the API |
| `run` | Starts a run and downloads both exports |
| `verify` | Recomputes every deterministic metric and per-strategy mean from a JSON export, and fails on any difference |

**Benchmark.** `examples/rag-benchmark`: 10 synthetic policy documents of a fictional bank and 30 labeled
questions:

- 10 factual;
- 6 paraphrased;
- 5 lexical (exact identifiers);
- 6 multi-hop;
- 3 unanswerable.

`validate.py` checks the labels against the corpus. `POST /evaluations/samples/banking-policies` installs it in a
workspace.

**Permissions and audit.**

- `evaluation:read` and `evaluation:manage` follow `knowledge:read` and `knowledge:manage` in every role. Runs also
  need `knowledge:query`.
- Dataset and run changes are audited: created, updated, imported, deleted, run created, completed, failed,
  cancelled, resumed, and deleted.

## Alternatives

- **Ragas, DeepEval, or TruLens:** model-heavy defaults, dependencies on specific providers, and metrics that do
  not separate deterministic from judged scores. The required deterministic metrics are short, and owning them makes
  their definitions explicit and testable.
- **Running evaluations in the API process:** a long run would outlive request credentials and process restarts.
- **Chunk-level relevance labels:** more precise, but tied to one chunking configuration. Document-level labels
  survive re-chunking and compare strategies across knowledge bases.

## Consequences

- Strategies are compared on stored, reproducible evidence, and every number can be recomputed from an export.
- Judge metrics depend on the judge model; the summary shows which model judged.

## Trade-offs

- Evaluations share the knowledge worker with ingestion (one queue), so a long run delays ingestion jobs.
- Delegations last at most one hour. Longer runs fail with `delegation_expired` and are resumed with a fresh one.

## Current implementation status

Implemented in Phase 7:

- `nexus_knowledge/evaluation/` and `api/evaluations.py`;
- the worker task, `secrets_box.py`, and `scripts/rag_eval.py`;
- the control plane permissions and the `knowledge-engine` delegation service.

Tests:

- `test_evaluation_metrics.py`: hand-computed examples.
- `test_evaluation_api.py`: four strategies on the sample, exports equal the API, `verify` detects tampering, crash
  and resume, cancellation, a revoked delegation, the labeled judge, and scoping.
- `test_evaluation_units.py`: the delegation contract and dataset files.
