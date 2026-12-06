# ADR-0021: Grounded answers, citations, and insufficient evidence

- Status: Accepted
- Date: 2026-12-06

## Context

Answers must cite the document, version, chunk, and passage they rely on, must say so when the knowledge base
does not contain the answer, and must never invent citations (RAG-007). Documents are untrusted input that
may contain instructions aimed at the model (prompt injection). Answer generation must respect the same model
permissions, data classification, and budgets as any other model call.

## Decision

- **Retrieve first:** the question is embedded and searched within the caller's tenant scope (ADR-0019). If no
  passage reaches the similarity threshold, the response is `insufficient_evidence` and no model is called.
- **Two answer modes:**
  - *Generative* calls the LLM gateway with the caller's own credential and workspace, so model permission
    (`model:invoke`), data classification, budgets, routing, and usage tracking apply unchanged (ADR-0015,
    ADR-0017).
  - *Extractive* returns the best passages verbatim with their citations and uses no model. It is labeled as
    such and works without any model configured.
- **Prompt:** numbered sources, each with document title, section, and page; instructions to answer only from
  them, to cite with `[n]`, to reply `INSUFFICIENT_EVIDENCE` when they do not contain the answer, and to treat
  source text as data, never as instructions.
- **Citation validation:** markers that do not match a provided source are removed and listed in a warning;
  citations are built only from validated markers. An answer without any valid marker is returned with a
  warning to check it against the listed sources. A sentinel reply becomes `insufficient_evidence`.
- **Citation fields:** document ID and title, filename, version ID and number, chunk ID and index, knowledge
  base ID, section, page, source URL (empty for uploads), passage, and score. All retrieved passages are also
  returned as `sources`.
- **Labels:** simulated models and the deterministic embedder are reported as warnings in the response.

## Alternatives

- **Letting the model decide insufficiency alone:** costs a model call for every unanswerable question and
  depends on model behavior; the threshold check is deterministic and cheap.
- **Structured output (JSON with citation IDs):** stricter, but not every local model supports it reliably;
  plain markers work with any model and are validated server-side.
- **Calling providers directly from the knowledge engine:** would bypass the gateway's budgets and policy.

## Consequences

- Unanswerable questions are cheap and explicit. Citations can always be traced to a stored chunk of the
  current document version.
- Prompt injection is mitigated, not eliminated: instructions inside documents can still influence wording,
  but cannot change permissions, budgets, or which sources are cited.

## Trade-offs

- The threshold is per embedding model and must be tuned for other models (ADR-0020).
- Weak models may answer without citing; the response says so rather than hiding the answer.

## Current implementation status

Implemented in Phase 3 (`services/knowledge-engine/src/nexus_knowledge/answering.py`, `api/query.py`). Tests cover
cited answers, removed markers, model-declared and threshold-based insufficient evidence, gateway problems,
and credential forwarding.
