# NexusAI Roadmap

Each phase delivers a working vertical slice. A phase is **Done** only when every acceptance criterion has
been verified by executed tests or documented manual verification, the documentation reflects the
implementation, and [TASKS.md](TASKS.md) and [CHANGELOG.md](CHANGELOG.md) are updated.

| Phase | Theme | Status |
|---|---|---|
| 0 | Architecture and planning | Done |
| 1 | Foundation: control plane, identity, tenancy, RBAC, audit, dashboard shell, CI | Done |
| 2 | LLM gateway | Done |
| 3 | Knowledge engine (classic RAG) | Done |
| 4 | Agent engine | Not started |
| 5 | MCP and approvals | Not started |
| 6 | Code intelligence and Agentic SDLC | Not started |
| 7 | Advanced RAG and evaluation | Not started |
| 8 | Enterprise distributed workflows | Not started |
| 9 | Observability | Not started |
| 10 | AWS integration | Not started |
| 11 | Production hardening and release | Not started |

---

## Phase 0 — Architecture and planning

**Scope:** inspect repository and environment; requirements; architecture; roadmap; task checklist;
`AGENTS.md`/`CLAUDE.md`; initial ADRs; data model; API conventions; event contracts; technology
responsibility matrix; acceptance criteria for every phase.

**Acceptance criteria**
1. `REQUIREMENTS.md`, `ARCHITECTURE.md`, `ROADMAP.md`, `TASKS.md`, `AGENTS.md`, `CLAUDE.md` exist and are consistent.
2. ADRs cover the decisions needed for Phase 1 (control plane framework, data ownership, tenant isolation,
   authentication tokens, RBAC, service boundaries, optional technologies, dependency versions).
3. Data model, API conventions, and event envelope are documented.
4. Every technology in the brief has a documented responsibility or is explicitly deferred.

**Verification:** document review (completed 2026-12-05).

---

## Phase 1 — Foundation

**Scope:** monorepo tooling (uv workspace, pnpm), Docker Compose core environment (edge, dashboard,
control-plane, PostgreSQL, Redis), Django control plane with configuration validation, structured logging,
correlation IDs, problem-details errors, health endpoints; authentication (register, login, refresh
rotation with reuse detection, logout, sessions, password change, JWKS); API keys; organizations,
memberships, workspaces; scoped RBAC; append-only audit log; dashboard shell (authentication, onboarding,
organization and workspace switching, members, workspaces, roles, API keys, audit log, sessions); CI
pipeline.

**Acceptance criteria**
1. `make up` (or the documented `docker compose` commands) starts the core environment on a clean machine,
   and `http://localhost:8300` serves the dashboard.
2. A user can register, log in, survive an access-token expiry through refresh-token rotation, and log out
   (session revoked server-side).
3. The user can create an organization, which provisions a default workspace and makes the creator an
   Organization Administrator, and can open that workspace in the dashboard.
4. A second user cannot see or access the first user's organization or workspace (`404`), verified by
   automated cross-tenant tests at the API level.
5. Members without a permission receive `403`; role assignment cannot escalate privileges; the last
   Organization Administrator cannot be removed.
6. Every state-changing operation and every authentication outcome produces an audit event; audit events
   cannot be updated or deleted through the application or ORM, and a database trigger rejects UPDATE/DELETE.
7. API keys authenticate requests within their organization and scopes, and stop working when revoked or
   expired.
8. Backend tests run against real PostgreSQL and pass; coverage of identity, tenancy, IAM, and audit modules
   ≥ 80%. Frontend lint, type check, unit tests, and build pass. A Playwright test covers register → create
   organization → open workspace against the running stack.
9. Ruff, mypy, ESLint, Prettier, and Bandit pass. CI workflows exist for lint, type check, tests, image
   builds, and dependency/container scanning (local execution of the same commands is reported; GitHub
   execution is reported separately).
10. README quick start, API conventions, OpenAPI schema, and security documentation match the implementation.

**Verification (2026-12-05, development machine):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `make up` from empty NexusAI volumes: exit 0 in ~21 s, 19 migrations applied, all services healthy; dashboard served at `:8300` |
| 2 | Met | `test_auth.py` (rotation, reuse detection, logout revocation); dashboard client tests (single-flight refresh on 401); Playwright sign-out + reload stays signed out |
| 3 | Met | `test_tenancy.py`; Playwright `onboarding.spec.ts` through the Compose edge |
| 4 | Met | `test_isolation.py`: 17 cross-tenant requests per principal type return 404; state unchanged |
| 5 | Met | `test_rbac.py` incl. concurrent last-administrator removal (exactly one succeeds) |
| 6 | Met | `test_audit.py`; live check: the trigger rejected `UPDATE`/`DELETE` even for the PostgreSQL superuser |
| 7 | Met | `test_api_keys.py` (scopes, revocation, expiry, owner role changes, workspace binding) |
| 8 | Met | 114 backend tests on PostgreSQL 18 (94% coverage), 30 Vitest tests, Playwright E2E 1/1 |
| 9 | Met | `make check` exit 0; Bandit and Trivy (lockfiles, Dockerfiles, three images) clean at HIGH/CRITICAL; first GitHub Actions run on `main` (2026-12-05): every CI and Security job passed, including Compose + Playwright end-to-end |
| 10 | Met | README, API conventions, OpenAPI export (`make openapi-check` clean), security docs updated |

---

## Phase 2 — LLM gateway

**Scope:** `llm-gateway` service on LiteLLM; provider and model configuration with encrypted credentials;
LM Studio and Ollama support (host access from Docker); streaming; structured output; tool calling;
capability detection; retries with backoff and jitter; circuit breakers; routing policies with
data-classification enforcement; budgets with reservations; token and cost tracking; deterministic labeled
test provider; model playground in the dashboard.

**Acceptance criteria**
1. A user configures a local LM Studio model through the dashboard, sends a real request, sees the response
   stream, and inspects recorded token usage and estimated cost (labeled as an estimate for local models).
2. A request that would exceed a budget is rejected before reaching the provider; concurrent reservations
   cannot overspend (tested with real PostgreSQL locks).
3. A workspace classified `restricted` cannot be routed to an unauthorized provider, including on fallback.
4. Fault injection demonstrates retry, backoff, circuit opening, half-open recovery, and approved fallback
   (DEMO-005 core).
5. The deterministic provider is visibly labeled in API responses and the UI.

**Verification (2026-12-06, development machine):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `e2e/lm-studio.spec.ts` (opt-in) through the edge against LM Studio on the host (Qwen 3.6 35B-A3B): provider added in the dashboard, model discovered and added with an operational estimate, answer streamed in the Playground (27 in / 35 out tokens, time to first token 30.5 s), cost $0.0000264 labeled "Operational estimate" in the Playground and in LLM usage |
| 2 | Met | `test_chat.py::test_budget_is_enforced_before_the_provider_is_called` (402 `budget_exceeded`, provider call count 0, `llm.request.denied` audited); `test_budgets.py::test_concurrent_reservations_never_overspend` (20 concurrent reservations of 0.10 USD against 1.00 USD on PostgreSQL 18: exactly 10 succeed) |
| 3 | Met | `test_chat.py::test_data_classification_is_enforced` (restricted workspace: explicit cloud model → 403 `data_classification_violation`; automatic routing picks the local model despite lower priority; catalog hides the cloud model); `test_units.py::TestRouting` (an unauthorized model is dropped even when named as a fallback) |
| 4 | Met | `test_chat.py::test_fallback_circuit_opening_and_half_open_recovery` (outage → fallback → circuit opens → half-open trial after reset → closed), `test_no_fallback_for_client_errors_and_503_when_all_circuits_open`, `test_units.py` breaker and full-jitter backoff tests |
| 5 | Met | API: `simulated: true` in JSON responses and in the `nexus.route` stream event (`test_smoke.py`, `test_units.py`). UI: `e2e/llm-gateway.spec.ts` asserts the "Simulated — no AI inference" label and `[Simulated]` text in the Playground; providers and models carry a Simulated badge |

Quality gates on 2026-12-06: control plane 126 tests (94% coverage) and gateway 72 tests (83%) on PostgreSQL 18;
55 Vitest tests; Playwright `onboarding` and `llm-gateway` specs through the edge; Ruff, mypy, ESLint, Prettier,
Bandit, and Trivy (lockfiles, Dockerfiles, gateway image) clean; GitHub Actions CI green on pull request #2.
Not verified: OpenAI, Anthropic, Gemini, Bedrock, and Ollama against live services. Deferred: response caching,
active periodic health checks, and circuit state shared across gateway replicas (see TASKS.md).

---

## Phase 3 — Knowledge engine

**Scope:** `knowledge-engine` and Celery `knowledge-worker` on RabbitMQ; object storage; upload with
validation and size/type limits; extraction (PDF, Markdown, text, HTML, DOCX, CSV); chunking strategies
(fixed, recursive, token, Markdown heading); local embeddings; Qdrant with mandatory tenant filters;
classic RAG with citations; document versioning, hashing, deduplication, retries, progress; knowledge base UI.

**Acceptance criteria**
1. A user uploads a document, watches ingestion progress, and asks a question that returns an answer with
   valid citations (document, version, chunk, passage).
2. Questions without supporting evidence produce an explicit insufficient-evidence response.
3. Cross-tenant retrieval is impossible: tests prove that queries cannot return another organization's
   chunks or embeddings (DEMO-007 knowledge portion).
4. Re-uploading identical content is deduplicated; a changed document creates a new version; failed
   ingestion can be retried.

**Verification (2026-12-06, development machine and GitHub Actions):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | Playwright `knowledge.spec.ts` through the edge, locally and in CI on PR #5 (create knowledge base → upload → progress → Ready → extractive answer whose citation shows the document and "within 14 days"). With the Compose stack (RabbitMQ worker, SeaweedFS, Qdrant, MiniLM): ingestion in 1.0 s; a generative answer from LM Studio (Qwen 3.6 35B-A3B) cited both statements `[1]` with document, version, section, and passage (6.6 s, cost labeled operational estimate); README screenshot `13-knowledge-answer.png` shows the same flow in the dashboard |
| 2 | Met | `test_unrelated_question_is_insufficient_evidence` (threshold: no model call); `test_model_without_evidence_reports_insufficient_evidence`; live: "Who won the football world cup in 2018?" stopped at the threshold, and "Can I get a refund on a digital gift card?" retrieved the refund passage but the real model answered `INSUFFICIENT_EVIDENCE`, returned as insufficient evidence |
| 3 | Met | `test_isolation.py`: two organizations with identical documents — every foreign knowledge base, document, version, chunk, upload, retry, and query returns 404; Qdrant searches with another tenant's scope return nothing even for identical vectors; deletes never cross tenants; PostgreSQL re-check of every hit |
| 4 | Met | `test_identical_content_is_deduplicated`, `test_changed_document_creates_a_new_current_version` (old version never cited, its vectors removed), `test_failed_ingestion_is_reported_and_can_be_retried` (transient failures retried up to 5 times, then manual retry succeeds), worker task tests; live: re-upload returned `deduplicated: true` |

Quality gates on 2026-12-06: control plane 127 tests (94%), gateway 72 (82%), knowledge engine 54 (83%, incl. the real
embedding model and S3 against SeaweedFS), 68 Vitest tests; Playwright `onboarding`, `llm-gateway`, and `knowledge`
specs pass locally and in CI; GitHub Actions CI green on PR #5 (all 9 jobs). Not verified: OCR for scanned PDFs (not
supported), OpenAI-compatible or Bedrock embeddings (Phase 7/10), live cloud object storage.

---

## Phase 4 — Agent engine

**Scope:** agent registry with versions; `agent-engine` with LangGraph; Supervisor and Research agents;
tool calling with permission checks; checkpoints in PostgreSQL; lifecycle state machine; budgets; skills
framework (packages, validation, assignment, tracking); short- and long-term memory; idempotent execution
submission; SSE execution timeline; execution detail UI.

**Acceptance criteria**
1. A multi-agent workflow (Supervisor → Research with RAG) executes a documented task, streaming its
   timeline to the dashboard in real time.
2. Killing the worker mid-execution and resuming continues from the last checkpoint without repeating
   completed side-effecting steps.
3. Invalid state transitions are rejected; iteration limits, deadlines, cancellation, and budgets terminate
   executions with structured errors.
4. Duplicate submissions with the same `Idempotency-Key` return the original execution; a different payload
   returns `409`.
5. A skill cannot expand an agent's tool permissions.

**Verification (2026-12-06, development machine; GitHub Actions on the Phase 4 pull request):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `test_supervisor_delegates_to_research_and_streams_a_timeline`, `test_parallel_delegations_run_concurrently`. Live, Compose stack with LM Studio (Qwen 3.6 35B-A3B, tools enabled): the Supervisor delegated two questions to two parallel Research agents. Each searched the knowledge base and answered with the policy citation, and the Supervisor saved a report and answered; the timeline streamed through the edge over SSE as it happened. The README screenshot run drove the same task from the dashboard's Run dialog and waited on the execution page until its live timeline showed "Completed" (`14-agent-execution.png`) |
| 2 | Met | `test_killed_worker_resumes_from_checkpoint_without_repeating_side_effects`. Live: the agent worker container got `SIGKILL` right after `create_report` completed (81.8 s). The redelivered job did not take over the execution while its heartbeat was fresh; the sweeper re-enqueued it after the heartbeat went stale and attempt 2 resumed from the checkpoint (`resumed` event). Only the final model call ran again: `create_report` ran once, one artifact, both Research children completed once |
| 3 | Met | `test_lifecycle_transitions` (invalid transitions raise; `409 invalid_transition` through the API), `test_iteration_limit_deadline_budget_and_cancellation` (`iteration_limit`, `deadline_exceeded`, `budget_exceeded`, queued cancel), `test_cancellation_while_running_stops_the_tree`, `test_pause_resume_and_retry`, `test_output_schema_is_enforced` |
| 4 | Met | `test_idempotent_submission` (replay returns the original execution with `Idempotent-Replay: true`; a different payload is `409 idempotency_conflict`); live: replay `200`, same execution ID |
| 5 | Met | `test_skills_cannot_expand_tool_permissions`: a skill requesting `create_report` appears in `requested_by_skills_but_not_granted`, is not offered to the model, and a forced call is `denied` with no artifact; `test_tools_require_the_requesters_permissions` covers delegation-based denials |

Quality gates on 2026-12-06: control plane 133 tests (93%), gateway 72 (82%), knowledge engine 52 + 2 opt-in (81%),
agent engine 44 (88%, real PostgreSQL and LangGraph checkpointer), 96 Vitest tests; Playwright `onboarding`,
`llm-gateway`, `knowledge`, and `agents` specs pass locally; Ruff, mypy (strict), Bandit, and the OpenAPI check are
clean. Not verified: MCP tools and approvals (Phase 5), sandboxed tools (Phase 6), cloud models for agents.

---

## Phase 5 — MCP and approvals

**Scope:** `mcp-hub` (client/host) with stdio and Streamable HTTP; local demo MCP server; tool discovery
and JSON Schema validation; tool risk categories and policy engine; approval center (request, approve,
reject, request changes, expire, cancel) bound to argument hashes; separation of duties; service accounts;
encrypted integration credentials; GitHub integration (optional credentials); invitation links.

**Acceptance criteria**
1. An agent invokes an authorized read-only tool successfully.
2. An external write tool is blocked until an authorized approver approves the exact action; modified
   arguments require a new approval; replaying an approval fails (DEMO-004).
3. Malicious tool descriptions or responses cannot trigger unauthorized tool calls (prompt-injection tests).
4. Every invocation and decision is audited.

**Verification (2026-12-06, development machine; GitHub Actions on the Phase 5 pull request):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `test_agent_calls_an_authorized_read_only_mcp_tool` (agent engine), `test_read_only_tool_runs_for_an_authorized_caller` (hub). Live, Compose stack with LM Studio (Qwen 3.6 35B-A3B): the Support agent called `desk/search_tickets` on the demo MCP server over Streamable HTTP and found SD-1001 |
| 2 | Met | `test_external_write_needs_an_approval_of_the_exact_action` (hub), `test_external_write_waits_for_an_approval_then_resumes` and the rejection, sub-agent, expired-delegation, and cancellation tests (agent engine), `test_approvals.py` (control plane: hash binding, single use, separation of duties, human-only decisions, triggers). Live through the edge: `notify_customer` blocked with `approval_required`; the requester got `403 separation_of_duties`; a security reviewer approved; modified arguments → `approval_mismatch`; the approved call ran once; replay → `approval_already_used`; changed arguments → a new approval. Live with the real model: the agent stopped in `WAITING_FOR_APPROVAL`, resumed after the approval (attempt 2), sent the notification once, and completed. Playwright `integrations.spec.ts` covers the same flow in the dashboard (invitation accepted in a second browser context) |
| 3 | Met | `test_untrusted_descriptions_outputs_and_rug_pulls` (hub: a description claiming pre-approval enables nothing; output with injected instructions triggers nothing and is truncated; changed and removed tools are disabled), `test_prompt_injection_in_tool_output_cannot_trigger_unapproved_actions` (agent engine: a model that obeys injected instructions calls an unassigned tool → denied, and an external write → waits for approval; nothing is sent) |
| 4 | Met | Hub audit events `tool.invoked`, `tool.denied`, `tool.failed`, `tool.approval_requested`, `integration.*`; control plane `approval.requested|approved|rejected|changes_requested|expired|cancelled|consumed`; invocation records with action hash and approval; live: all of them arrived in the organization's audit log |

Quality gates on 2026-12-06: control plane 216 tests (95%), gateway 72 (82%), knowledge engine 52 + 2 opt-in (81%),
agent engine 51 (87%), MCP hub 13 (88%, incl. real stdio and Streamable HTTP), demo MCP server 3 (90%), 117 Vitest
tests; Playwright `onboarding`, `llm-gateway`, `knowledge`, `agents`, and `integrations` specs pass locally; Ruff, mypy
(strict), Bandit, and the OpenAPI check are clean. Not verified: GitHub and other credentialed MCP servers against live
accounts, legacy SSE transport (not implemented; Streamable HTTP and stdio only).

---

## Phase 6 — Code intelligence and Agentic SDLC

**Scope:** repository connection and indexing; Tree-sitter analysis for Python, JavaScript, TypeScript,
Java; code graph and visualization; semantic code search; sandbox runner with documented isolation; Code
Intelligence, Architect, Developer, QA, Security, Reviewer, Documentation agents; diff viewer; test and
security result views; PR preparation and approval-gated PR creation; sample Django banking API.

**Acceptance criteria**
1. The primary Agentic SDLC demonstration (DEMO-001) runs end to end on the sample repository: real code
   changes in an isolated sandbox, real test and Bandit output, a reviewable diff, an approval gate, and a
   final report with cost, latency, tool calls, and audit events.
2. Sandboxes run non-root with resource limits, no network by default, no host credentials, and no host
   Docker socket; isolation limits are documented.
3. Without approval, no push or PR occurs; with approval, exactly one PR is created even under retries.

**Verification (2026-12-06, development machine; GitHub Actions on the Phase 6 pull request):**

| # | Result | Evidence |
|---|---|---|
| 1 | Partially met | Engine level: `test_agentic_sdlc_end_to_end` runs the real engine through all stages with a scripted model (plan approval, implementation, tests, scan, review, docs, diff, PR approval, report with duration, model calls, tokens, tool calls, approvals, test and scan results, PR, and audit actions). Live infrastructure through the edge: the sample repository indexed in 5 s (33 files, 4 models, 5 endpoints, 34 tests), semantic search found `daily_limit_status`, a real sandbox started through the Docker proxy in 1.1 s, the sample's 51 tests passed inside it, Bandit reported 0 findings, writes and diffs worked, traversal was refused. **Not verified:** the full run with a real local model — two attempts failed because the 20 GB model, the 12 GB Docker VM, and other applications exceeded the machine's 32 GB (swap full, provider timeouts); verification was deferred by the user |
| 2 | Met | `test_sandboxes.py` inspects real containers: uid/gid 10001, read-only root, `network_mode=none` with no routes, all capabilities dropped, no-new-privileges, no binds, PID and memory limits (400 MB under 256 MB is killed), no Docker socket inside; the runner reaches Docker only through the proxy (41 Docker tests passed through it; images/volumes/info/events refused). Limits and the production boundary are documented in ADR-0030 |
| 3 | Met | `test_agentic_sdlc_end_to_end`: no PR before the change approval; after approval the worker is killed right after the PR call and resumed — still exactly one PR; `test_rejected_change_opens_no_pull_request`; hub approvals are single-use (Phase 5) and the demo code host is idempotent per branch (`test_demo_code_hosting_is_idempotent_per_branch`) |

Quality gates on 2026-12-06: control plane 216 tests (95%), gateway 72 (82%), knowledge engine 134 + 2 opt-in (92%),
agent engine 56 (87%), MCP hub 13 (88%), demo MCP server 4 (91%), sandbox runner 111 (93%, real Docker), 169 Vitest
tests; Playwright `onboarding`, `llm-gateway`, `knowledge`, `agents`, `integrations`, and `repositories` specs pass
locally; Ruff, mypy (strict, 234 files), Bandit, and the OpenAPI check are clean. Not verified: the real-model DEMO-001
run (above), live Git clones from public hosts, GitHub pull requests.

---

## Phase 7 — Advanced RAG and evaluation

**Scope:** reranking, multi-query, RAG-Fusion, hybrid (Elasticsearch + Qdrant), Self-RAG-inspired,
corrective, GraphRAG (Neo4j); code-aware and parent-child chunking; RAG Playground; evaluation datasets,
deterministic and model-based metrics, exports, reproducible scripts.

**Acceptance criteria**
1. A user compares at least four strategies on a reproducible dataset and sees per-strategy chunks,
   answers, citations, latency, tokens, cost, and metrics.
2. Deterministic metrics are verified by unit tests on hand-computed examples; model-based metrics are
   labeled.
3. Exports (CSV/JSON) reproduce the displayed results.

**Verification (2026-12-07, development machine with the enterprise profile; GitHub Actions on the Phase 7 pull
request):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | Live, through the dashboard (`e2e/rag-evaluation.spec.ts`, real embedding model and cross-encoder, Elasticsearch, Neo4j): the bundled benchmark (30 questions, K = 5) evaluated with Classic, Reranking, Hybrid, and GraphRAG, with per-strategy passages, answers, citations, latency, tokens, cost, and metrics. Results: Classic P@5 0.230 · R@5 0.963 · MRR 0.981 · NDCG 0.953 · evidence 0.833 (p50 36 ms); Reranking 0.237 · 0.981 · 0.981 · 0.969 · 0.889 (p50 534 ms); Hybrid 0.237 · 0.981 · 0.981 · 0.969 · 0.889 (p50 62 ms); GraphRAG 0.074 · 0.370 · 0.370 · 0.370 · 0.333 (p50 17 ms; heuristic entity graph). The engine test `test_sample_benchmark_run_compares_four_strategies_and_exports_reproduce_it` covers four strategies including a model-based one through a fake gateway. **Not verified with a real model:** Multi-query, RAG-Fusion, Self-RAG-inspired, Corrective, generative answers in runs, and the LLM-as-a-judge (no small local model is installed) |
| 2 | Met | `test_evaluation_metrics.py`: Precision@K, Recall@K, MRR, NDCG@K, evidence recall, citation correctness, means, and percentiles on hand-computed examples; judge metrics are stored under `judge` with `method: llm_as_a_judge` and the judge model, shown in a separate "LLM-as-a-judge" table, and a simulated judge yields no scores (`test_judge_metrics_are_labeled_and_simulated_judges_give_no_scores`) |
| 3 | Met | JSON and CSV exports are built from the stored rows with the API's own serializers: the test asserts the export's summary and results equal the API's, every CSV metric cell equals the displayed value, and `scripts/rag_eval.py verify` recomputes every deterministic metric and per-strategy mean (and fails on a tampered export); the live e2e export carries 30 results per strategy |

Quality gates on 2026-12-07: knowledge engine 196 passed + 3 opt-in (90% coverage, real PostgreSQL, Qdrant,
Elasticsearch 9.5, Neo4j 2026.10), control plane 216, Vitest 173, Playwright 7 specs (including `rag-evaluation`),
Ruff, mypy strict, and the OpenAPI check.

---

## Phase 8 — Enterprise distributed workflows

**Scope:** visual workflow builder (React Flow) with constrained expression language; transactional outbox
and Kafka domain events; idempotent consumers; dead-letter queues with authorized replay; Flowable via
Spring Boot with BPMN templates and bpmn-js; saga with compensation; optimistic locking for workflow
definitions; feature flags.

**Acceptance criteria**
1. A long-running business workflow survives restarts of the workflow bridge, agent engine, and workers
   without duplicating an approved external operation (DEMO-003, DEMO-006).
2. Outbox events are published at least once and consumed exactly once in effect (processed-event records).
3. Saga failures trigger the documented compensations; non-reversible effects are reported honestly.

**Verification (2026-12-07, development machine with the enterprise profile; GitHub Actions on the Phase 8 pull
request):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | Live (`scratchpad` script against `make up-enterprise`, recorded in TASKS.md): a workflow Transform → Human Approval → MCP Tool (`desk/notify_customer`, external write) → End. While the human approval waited, the workflow bridge, the workflow worker, and the agent engine were restarted; the decision was still delivered (Kafka) within about one second. While the tool's own approval waited, the worker and the bridge were restarted again. After approval the run completed and the demo service desk recorded exactly **one** notification (the worker's job record shows one attempt). A repeated start with the same idempotency key returned the same run. Engine tests cover crash replay (`test_a_recorded_success_is_replayed_without_running_the_node_again`), waits without spent retries, and external writes that never retry |
| 2 | Met | Live: 6/6 `approval.decided` outbox rows published by `domain-event-relay` (idempotent confluent-kafka producer) and 6 processed-event records in the worker; no dead letters. Tests: `test_domain_events.py` (written in the decision's transaction, rolled back with it, relayed once, backoff on produce or delivery failure) and the worker's `test_events.py` (duplicates acknowledged without effect, malformed and repeatedly failing events dead-lettered with history, authorized and audited replay/discard, cross-workspace isolation) |
| 3 | Met | Live: a parallel workflow whose HTTP Request branch fails (flag `workflow_http_requests` off) after the Human Approval branch created its approval; the run was reported failed with compensation `cancel_approval: compensated`, and the approval request's status became `cancelled`. Tests: reverse-order compensation with an already-finished agent execution, `irreversible` entries reported for external tool writes, and the Error Handler `compensate` action destroying a sandbox |

The dashboard flow (blank canvas, validation after save, publish with the bpmn-js diagram, run to completion, the
`workflows` flag hiding the module) is covered by `e2e/workflows.spec.ts`.

---

## Phase 9 — Observability

**Scope:** Langfuse (default) and optional LangSmith; OpenTelemetry instrumentation; Prometheus metrics;
Grafana dashboards; LLM analytics; agent traces; SLI/SLO reporting; telemetry redaction.

**Acceptance criteria**
1. One agent execution is correlated across logs, tool invocations, model usage, and distributed traces by a
   shared identifier.
2. Dashboards show measured data only; SLO targets are labeled as targets.
3. Redaction tests prove that secrets and configured sensitive fields never reach telemetry backends.

**Verification (2026-12-07, development machine with `make up-observability`):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `scripts/verify_observability.py`: a Research agent execution on a simulated model completed; Jaeger trace `<execution UUID>` contains spans from agent-worker, control-plane, knowledge-engine, and llm-gateway (`agent.execution.run`, `tool knowledge_search`, `retrieve classic`, `chat sim-chat`); agent-worker log lines carry the same trace ID; the gateway's usage records share the correlation ID; Langfuse shows the GENERATION, TOOL, and SPAN observations with session = execution ID |
| 2 | Met | Grafana dashboards are generated from measured Prometheus series only; SLO targets are separate `nexus:slo_target:*` rules drawn as dashed "Target (configured)" lines |
| 3 | Met | `services/llm-gateway/tests/test_telemetry.py`: bearer tokens, API keys, JWTs, private keys, URL passwords, `key=value` secrets, configured fields, and prompts never reach the exporter; a real gateway call's spans and metrics contain no prompt text |

---

## Phase 10 — AWS integration

**Scope:** Bedrock models and embeddings; optional Bedrock Agents adapter; AgentCore Runtime, Gateway,
Identity, Memory, Observability integrations; Terraform templates (never auto-applied); least-privilege IAM.

**Acceptance criteria**
1. Configuration and adapters are covered by automated tests that do not require AWS credentials.
2. Every cloud integration is documented with setup, cost, cleanup, and an explicit **tested** or
   **untested** verification status.

**Verification (2026-12-07):** AC1 met — `test_bedrock.py` (gateway), `test_bedrock_embeddings.py` (knowledge), and
`test_aws.py` (agents) run without AWS credentials using botocore's Stubber against the real API models. AC2 met —
[docs/cloud/aws.md](docs/cloud/aws.md) lists setup, cost, cleanup, and status for every integration; all are
**untested against AWS** (no account), AgentCore Gateway/Identity not implemented, Terraform not validated (not
installed).

---

## Phase 11 — Production hardening and release

**Scope:** Kubernetes manifests and Helm charts; network policies; HPA; deployment strategies (rolling,
blue-green example); load tests (Locust) with documented methodology; failure simulations; security
hardening (including PostgreSQL row-level security evaluation, OIDC); real screenshots; license inventory;
release preparation.

**Acceptance criteria**
1. Helm charts lint and install on a local cluster; probes, limits, and policies are verified.
2. Load test results are measured and documented with hardware and configuration; no invented numbers.
3. The project completion criteria in brief §37 are all satisfied or explicitly reported as not satisfied.

**Verification (2026-12-08):**

| # | Result | Evidence |
|---|---|---|
| 1 | Met | `helm lint` passes. The chart (57 resources) installed on kind 1.37 (arm64) with all 16 pods ready; through the edge, `/edge/health` returned 200 and a registration returned 201 ([docs/operations/kubernetes.md](docs/operations/kubernetes.md), ADR-0044). Network policies were created but not enforced: kind's default CNI does not enforce them |
| 2 | Not met | Load testing was deferred by the user. The Locust scenario and the method are documented in [docs/operations/load-testing.md](docs/operations/load-testing.md); no numbers are published |
| 3 | Met | [docs/completion-report.md](docs/completion-report.md): 20 criteria met and 3 partially met (real-model runs and AWS), with evidence |

Also delivered:
- the security hardening evaluation (row-level security and OIDC recorded as follow-ups);
- the license inventory ([docs/legal](docs/legal/third-party.md));
- the redesigned dashboard (ADR-0045);
- refreshed README screenshots and GIFs recorded from the running application.

---

## Environment assumptions recorded in Phase 0

- Development machine: Apple M-series (arm64), 12 cores, 32 GB RAM, macOS 27.
- Docker Desktop 29.10 with a VM memory limit of ~7.7 GB, shared with other running projects (~5.4 GB in
  use at the time of inspection). The core profile fits; the enterprise profile requires raising the Docker
  Desktop memory limit or stopping other stacks.
- No local JDK: Flowable and Spring Boot are built and run in containers.
- LM Studio is installed with local models (Qwen family, Nomic embedding model); its server is off by
  default and is used from Phase 2.
