# NexusAI — Requirements

> **From business requirements to intelligent execution.**

| | |
|---|---|
| Status | Living document — baseline v1 (Phase 0, December 2026) |
| Source | Product brief (`development.txt`) and persistent development rules (`rules.txt`) |
| Related | [ARCHITECTURE.md](ARCHITECTURE.md) · [ROADMAP.md](ROADMAP.md) · [TASKS.md](TASKS.md) · [docs/adr](docs/adr/README.md) |

This document turns the product brief into numbered, verifiable requirements. [ROADMAP.md](ROADMAP.md)
assigns them to phases with acceptance criteria, and [TASKS.md](TASKS.md) tracks implementation status.
The brief remains the authoritative statement of intent; where this document is more specific, it records
a decision that is explained in an ADR.

## 1. Conventions

- **ID format:** `<AREA>-<NNN>`. IDs are stable. Retired requirements are struck through, never reused.
- **Priority:** **MUST** — required for functional completeness (§11). **SHOULD** — expected; a deviation
  requires an ADR. **MAY** — optional or opt-in.
- **Phase:** the implementation phase in [ROADMAP.md](ROADMAP.md) (`P0`–`P11`).
- **Status** lives in [TASKS.md](TASKS.md), not here.
- A requirement is **satisfied** only when implementation, executed and passing tests, security controls,
  documentation, and the phase acceptance criteria are all in place (§10).

## 2. Product scope

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| PRD-001 | NexusAI is a self-hosted, multi-tenant enterprise AI platform that combines agents, skills, tools (MCP), knowledge (RAG), visual and business workflows, human approvals, and observability in one coherent product. It is not a chatbot, a static dashboard, or a thin LLM wrapper. | MUST | P0–P11 |
| PRD-002 | The default local installation runs without any cloud account or paid API key. | MUST | P1 |
| PRD-003 | The primary end-to-end demonstration is the Agentic SDLC workflow (DEMO-001), visible in the UI in real time. | MUST | P6 |
| PRD-004 | The product is original: no copied proprietary interfaces or implementations of Dify, n8n, LangSmith, Langfuse, Cursor, LiteLLM, or Flowable. | MUST | all |
| PRD-005 | All source code, comments, documentation, API descriptions, and UI text are written in professional English. The dashboard additionally offers a Turkish translation of its English UI text (ADR-0045). | MUST | all |
| PRD-006 | Original code is MIT-licensed; third-party licenses are inventoried and verified compatible before release. | MUST | P11 |
| PRD-007 | Repository name `nexus-ai-platform`; tagline "From business requirements to intelligent execution." | MUST | P0 |

## 3. Identity, tenancy, and access (IAM)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| IAM-001 | Email and password registration and login. Passwords hashed with Argon2id and validated for strength. | MUST | P1 |
| IAM-002 | Short-lived JWT access tokens and JWT refresh tokens with rotation on every use. Reuse of a rotated refresh token outside a short leeway revokes the whole session. | MUST | P1 |
| IAM-003 | Token revocation: logout, revocation of individual sessions, and revocation of all other sessions on password change. Revoked sessions invalidate their access tokens immediately. | MUST | P1 |
| IAM-004 | API key authentication. Keys are high-entropy, shown once, stored only as keyed hashes, bound to one organization (optionally one workspace), limited to an explicit subset of the owner's permissions, expirable, and revocable. | MUST | P1 |
| IAM-005 | Optional OAuth 2.0 / OIDC single sign-on. | MAY | P11 |
| IAM-006 | Core entities: User, Organization, OrganizationMembership, Workspace, Role, Permission, RoleAssignment, APIKey, AuditEvent (P1); ServiceAccount and IntegrationCredential (P5); FeatureFlag (P8). | MUST | P1+ |
| IAM-007 | System roles: Platform Administrator, Organization Administrator, Developer, AI Engineer, Operator, Security Reviewer, Auditor, Viewer. | MUST | P1 |
| IAM-008 | Granular `resource:action` permissions (for example `agent:execute`, `tool:execute_write`, `approval:approve`, `audit:read`, `model:configure`), evaluated server-side on every request. | MUST | P1+ |
| IAM-009 | Role assignments are scoped to the platform, an organization, or a single workspace. Effective permissions in a workspace are the union of organization-scoped and workspace-scoped assignments. | MUST | P1 |
| IAM-010 | Every tenant-owned resource belongs to exactly one organization (and one workspace where applicable). Isolation is enforced in the backend for database queries and — as they are introduced — vector search, full-text search, graphs, object storage, agent state, cache entries, background tasks, tool credentials, and audit records. | MUST | P1+ |
| IAM-011 | Requests for resources of an organization the principal does not belong to return `404` (no existence disclosure). Insufficient permission inside an organization returns `403`. | MUST | P1 |
| IAM-012 | Privilege escalation is prevented: a principal can only grant roles or API key scopes whose permissions it already holds. Agents and skills can never grant or expand permissions. | MUST | P1 |
| IAM-013 | An organization always keeps at least one Organization Administrator; concurrent changes cannot remove the last one. | MUST | P1 |
| IAM-014 | Registration mode is configurable: `open`, `invite_only`, or `disabled`. | SHOULD | P1 |
| IAM-015 | Service accounts for non-human principals, with role assignments and API keys. | SHOULD | P5 |
| IAM-016 | Invitation links so administrators can add people without learning whether an email is registered. | SHOULD | P5 |
| IAM-017 | Automated cross-tenant integration tests exist for every tenant-scoped API. | MUST | P1+ |

## 4. LLM gateway (LLM)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| LLM-001 | Unified chat completion interface over OpenAI, Anthropic, Google Gemini, Amazon Bedrock, Ollama, LM Studio, and custom OpenAI-compatible endpoints, implemented with LiteLLM. | MUST | P2 |
| LLM-002 | Provider and model configuration through the platform. Provider credentials are encrypted at rest and never returned to clients or included in prompts. | MUST | P2 |
| LLM-003 | Streaming responses, structured output, tool calling, and model capability detection. | MUST | P2 |
| LLM-004 | Model health monitoring, retry policies with exponential backoff and jitter, circuit breakers, timeouts, and provider rate limiting. | MUST | P2 |
| LLM-005 | Routing policies: lowest latency, lowest estimated cost, highest configured quality, local models only, organization-approved models only, custom priority order. | MUST | P2 |
| LLM-006 | Data-classification-aware routing: data is never routed (including on fallback) to a provider that is not authorized for the workspace's classification. | MUST | P2 |
| LLM-007 | Per-user and per-organization budgets, enforced by reservation before a request and reconciled with actual usage afterwards. | MUST | P2 |
| LLM-008 | Token and cost tracking based on provider usage data or configured pricing. Local model costs are configurable operational estimates and are never presented as provider charges. | MUST | P2 |
| LLM-009 | Request correlation IDs propagated through every model call. | MUST | P2 |
| LLM-010 | Response caching; optional semantic caching partitioned by organization, model configuration, prompt version, and data sensitivity. | SHOULD | P2 |
| LLM-011 | Context window management: token counting, context budget allocation, conversation summarization, relevant memory selection, RAG context prioritization, truncation policies, reserved output budget, tool result size limits, and support for differing window sizes. | MUST | P2/P4 |
| LLM-012 | A deterministic demo/test model provider that is explicitly labeled as simulated wherever its output appears. | MUST | P2 |
| LLM-013 | At least one working local LLM integration (LM Studio and/or Ollama) with configurable base URLs, including access to a host-side model server from Docker. | MUST | P2 |

## 5. Agents, skills, and memory (AGT, SKL, MEM)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| AGT-001 | Versioned agent configuration: name, description, system prompt, model, temperature, max output tokens, max iterations, execution timeout, tools, skills, knowledge bases, memory configuration, structured output schema, approval policies, token budget, cost budget, retry policy. | MUST | P4 |
| AGT-002 | Default agents: Supervisor, Research, Code Intelligence, Architect, Developer, QA, Security, Reviewer, Documentation, and Deployment (staging actions only; production deployment out of scope). | MUST | P4/P6 |
| AGT-003 | Lifecycle states `CREATED`, `QUEUED`, `RUNNING`, `WAITING_FOR_TOOL`, `WAITING_FOR_APPROVAL`, `PAUSED`, `RETRYING`, `COMPLETED`, `FAILED`, `CANCELLED`, `TIMED_OUT` with enforced valid transitions. | MUST | P4 |
| AGT-004 | Controlled agent loop with authorized context loading, permission validation before every tool call, iteration limits, deadlines, cancellation, budget enforcement, and structured errors. Loops are always bounded. | MUST | P4 |
| AGT-005 | Persistent LangGraph checkpoints: resume interrupted executions, retry failed nodes, inspect and compare attempts, replay read-only operations only. Irreversible or external side effects are never replayed automatically. | MUST | P4 |
| AGT-006 | Parallel agent execution and conditional branching. | MUST | P4 |
| AGT-007 | Real-time streaming of observable actions, tool arguments and results, and concise decision summaries. Private model chain-of-thought is never requested or exposed. | MUST | P4 |
| AGT-008 | Agents never fabricate tool responses, file changes, test output, or external state; displayed results come from recorded executions. | MUST | P4+ |
| SKL-001 | Versioned skill packages containing `SKILL.md`, metadata, instructions, input/output schemas, allowed tools, optional scripts, supporting documentation, version, and security classification. | MUST | P4 |
| SKL-002 | Skill discovery, installation, versioning, validation, assignment, execution tracking, permission enforcement, and workspace-specific registries. | MUST | P4 |
| SKL-003 | Imported skills and scripts are untrusted. A skill cannot expand an agent's permissions by requesting access in its instructions. | MUST | P4 |
| SKL-004 | Example skills from brief §9, at minimum those used by the demonstrations. | SHOULD | P4/P6 |
| MEM-001 | Short-term memory: execution context, recent messages, intermediate agent outputs, workflow state, temporary tool results. | MUST | P4 |
| MEM-002 | Long-term memory: explicitly retained user preferences, approved organizational knowledge, relevant prior task summaries, approved reusable insights. | MUST | P4 |
| MEM-003 | Semantic retrieval, recency and metadata filtering, summarization, deduplication, expiration, deletion, export, inspection, organization isolation, configurable retention. | MUST | P4/P9 |
| MEM-004 | Confidential tool results and sensitive personal information are never promoted to long-term memory automatically. | MUST | P4 |

## 6. Knowledge, retrieval, and evaluation (RAG, EVAL)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| RAG-001 | Sources: PDF, Markdown, plain text, HTML, DOCX, CSV, GitHub repositories, API documentation, architecture documents, runbooks, security policies, local source code, approved websites. | MUST | P3/P6/P7 |
| RAG-002 | Asynchronous ingestion: validation, unsafe-content checks where supported, extraction, metadata extraction, normalization, chunking, embeddings, vector indexing, full-text indexing, optional graph extraction, index validation, status reporting. | MUST | P3/P7 |
| RAG-003 | Incremental indexing, content hashing, duplicate detection, document versioning, reindexing, deletion, failed-ingestion retries, progress tracking, metadata filters. | MUST | P3 |
| RAG-004 | Chunking strategies: fixed-size, recursive character, token-based, Markdown heading, code-aware, parent-child; configurable size and overlap. | MUST | P3/P7 |
| RAG-005 | Embeddings via local sentence-transformers, OpenAI-compatible APIs, and Bedrock. Model name and version are stored; incompatible dimensions are never mixed in one index. | MUST | P3/P10 |
| RAG-006 | Retrieval strategies behind one interface: Classic, Reranking, Multi-Query, RAG-Fusion (Reciprocal Rank Fusion), Hybrid (Elasticsearch + Qdrant), Self-RAG-inspired (labeled as distinct from the trained Self-RAG model), Corrective RAG (external retrieval disabled by default for sensitive workspaces), GraphRAG. | MUST | P3/P7 |
| RAG-007 | Citations with document ID, title, section, chunk ID, page (when available), source URL (when applicable), document version, and retrieved passage. Insufficient evidence is stated explicitly; citations are never invented. | MUST | P3 |
| RAG-008 | Mandatory organization and workspace filters on every vector, lexical, and graph query, applied server-side. | MUST | P3/P7 |
| EVAL-001 | RAG Playground: choose knowledge base, strategies, top-k, similarity threshold, reranking; compare chunks, answers, citations, latency, tokens, and cost side by side. | MUST | P7 |
| EVAL-002 | Evaluation datasets with question, expected answer, relevant document references, expected evidence, and metadata. | MUST | P7 |
| EVAL-003 | Deterministic metrics (Precision@K, Recall@K, MRR, NDCG, citation correctness) when labels exist; model-based metrics (answer relevance, faithfulness, context relevance) labeled as LLM-as-a-judge; latency, tokens, cost. | MUST | P7 |
| EVAL-004 | CSV and JSON exports, reproducible evaluation scripts, sample benchmark datasets. Results are never invented. | MUST | P7 |
| EVAL-005 | Prompt, model, agent workflow, and tool-calling evaluations; regression datasets; prompt version comparison; human feedback; evaluation history. | SHOULD | P9 |

## 7. Tools, code, SDLC, workflows, and cloud (MCP, CODE, SDLC, WF, BPM, AWS)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| MCP-001 | NexusAI acts as an MCP client/host and exposes selected capabilities through its own MCP server, using the official MCP SDK. | MUST | P5 |
| MCP-002 | Transports: stdio and Streamable HTTP. Legacy SSE only when required for compatibility. | MUST | P5 |
| MCP-003 | Server registration, tool/resource/prompt discovery, JSON Schema validation, invocation, connection management, authentication, connection timeouts, health monitoring, per-tool permission configuration, execution auditing. | MUST | P5 |
| MCP-004 | Adapters or supported MCP connections for GitHub, Jira, Figma, PostgreSQL, Kubernetes, filesystem, and internal REST APIs; integrations needing credentials are optional. | SHOULD | P5+ |
| MCP-005 | A fully functional local demonstration MCP server that needs no external credentials. | MUST | P5 |
| MCP-006 | Tool risk categories: read-only, internal write, external write, privileged, destructive. Every invocation passes a policy check; sensitive and external state-changing actions require explicit approval. | MUST | P5 |
| MCP-007 | Argument validation, output size limits, execution deadlines, allowlists, and audit logging. No arbitrary command execution, unauthorized file access, cross-tenant access, credential exposure, unrestricted network access, or unapproved external modification. | MUST | P5 |
| MCP-008 | Tool descriptions, tool responses, retrieved documents, and repository contents are untrusted data; prompt injection cannot bypass permission checks. | MUST | P5 |
| CODE-001 | Language-aware parsing (Tree-sitter) for Python, JavaScript, TypeScript, and Java. | MUST | P6 |
| CODE-002 | Extraction of repository tree, modules, classes, functions, imports, reliably identifiable call relationships, API endpoints, database models, tests, configuration files, and dependency manifests. | MUST | P6 |
| CODE-003 | Code graph entities (Repository, File, Module, Class, Function, Endpoint, DatabaseModel, Test, Dependency) and relationships (IMPORTS, CONTAINS, CALLS, EXTENDS, IMPLEMENTS, EXPOSES, REFERENCES, TESTS, DEPENDS_ON), explorable in Neo4j. | MUST | P6/P7 |
| CODE-004 | Interactive dependency visualization, file- and function-level graphs, change-impact analysis, semantic code search, repository Q&A, architecture summaries, dead-code candidates, PR risk assessment. | MUST | P6 |
| CODE-005 | Verified static relationships are distinguished from AI-inferred relationships; static-analysis limitations are documented. | MUST | P6 |
| CODE-006 | Generated documentation (overview, architecture, modules, API, dependency and Mermaid diagrams, onboarding, wiki) references the relevant source files. | MUST | P6 |
| SDLC-001 | Workflow stages: requirement analysis, repository inspection, policy retrieval, architecture planning, implementation approval, code generation, test execution, security scanning, code review, documentation, final approval, pull request creation. | MUST | P6 |
| SDLC-002 | Workspace UI: file tree, Monaco editor (read-only inspection), diff viewer, agent activity timeline, test results, security findings, architecture plan, task checklist, approval panel, artifacts. | MUST | P6 |
| SDLC-003 | Sandboxed implementation: ephemeral isolated runtime, non-root, resource and time limits, filesystem isolation, network denied by default, no privileged containers, no host Docker socket in agent-controlled containers, no host credentials, restricted environment, dependency installation policy, cleanup, artifact retention. The additional isolation boundary required for public multi-tenant use is documented. | MUST | P6 |
| SDLC-004 | Git: clone, branch, status, diff, local commits, PR preparation; external pushes and PR creation only after human approval; no automatic pushes to protected branches, no automatic merges, no destructive Git operations without separate authorization. | MUST | P6 |
| SDLC-005 | Sample Django banking API repository with synthetic data only. | MUST | P6 |
| WF-001 | React Flow workflow editor with the node types in brief §15; each node has configuration, input and output schemas, timeout, retry policy, error handling, permission requirements, and execution limits. | MUST | P8 |
| WF-002 | Validation, drafts, publishing, versioning with optimistic locking, execution history, variables, conditional branching, parallel execution, templates, subworkflows, pause/resume, cancellation, import/export, live execution highlighting. | MUST | P8 |
| WF-003 | Conditions use a constrained, validated expression language. Python `eval` or unrestricted code evaluation is forbidden. | MUST | P8 |
| WF-004 | LangGraph executes agentic graphs; Flowable executes BPMN business processes; a documented contract connects them; no two engines share one execution responsibility. | MUST | P4/P8 |
| BPM-001 | Spring Boot service embedding Flowable: deployment, instances, service tasks, external workers, human tasks, user/group assignment, timers, escalation, variables, status, completion, cancellation, compensation. | MUST | P8 |
| BPM-002 | BPMN templates: Agentic SDLC approval, enterprise document approval, customer support escalation, security incident review, banking API change request. | MUST | P8 |
| BPM-003 | bpmn-js process visualization in the dashboard. | MUST | P8 |
| BPM-004 | Python workers use documented, authenticated APIs; business workflows survive restarts; external actions are idempotent and follow the same approval rules as direct agent execution. | MUST | P8 |
| AWS-001 | AWS integrations are optional, use official SDKs and currently supported APIs, and are verified against actual service capabilities and regions. | MUST | P10 |
| AWS-002 | Amazon Bedrock: model discovery/configuration, invocation, streaming where supported, embeddings, IAM authentication, region configuration, usage tracking, capability mapping. | MUST | P10 |
| AWS-003 | Optional Bedrock Agents adapter, kept distinct from the LangGraph engine and from AgentCore. | SHOULD | P10 |
| AWS-004 | AgentCore Runtime (deploy/invoke a LangGraph agent, sessions, health), Gateway (tool exposure), Identity (inbound/outbound auth), Memory (behind the common memory interface), Observability (trace correlation). | SHOULD | P10 |
| AWS-005 | Cloud safety: no automatic billable resources, no hardcoded credentials, no deployment without explicit authorization, least-privilege IAM, cost and cleanup documentation, tested vs. untested integrations clearly marked. | MUST | P10 |

## 8. Approvals, observability, and distributed systems (APR, OBS, DIST)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| APR-001 | Approval requests record the action, requesting agent and user, target resource, tool, exact validated arguments, expected effects, risk classification, supporting evidence, expiration, and required approver role. | MUST | P5 |
| APR-002 | Decisions: approve, reject, request modifications, expire, cancel. | MUST | P5 |
| APR-003 | Approval is required for external repository modifications, PR creation, external issue creation, privileged Kubernetes actions, sensitive data access, operations above configured cost thresholds, and sensitive workflow changes. | MUST | P5 |
| APR-004 | An approval is bound to a canonical hash of the exact action and arguments, is single-use, and cannot be replayed; any change requires a new approval. | MUST | P5 |
| APR-005 | Separation of duties where configured (a requester cannot approve their own request). | MUST | P5 |
| APR-006 | Approval history is immutable to the application. | MUST | P5 |
| OBS-001 | Langfuse (self-hosted) is the default AI observability backend; LangSmith is optional; neither is required to run the other. | MUST | P9 |
| OBS-002 | Agent telemetry: execution, agent, workflow and parent IDs; provider and model; input/output tokens; duration; time to first token; tool duration and success rate; retries; error type; cost; retrieval strategy and sources; approval and execution status. | MUST | P9 |
| OBS-003 | OpenTelemetry tracing, Prometheus metrics, Grafana dashboards for request rate, error rate, P50/P95/P99 latency, DB connections, Kafka consumer lag, RabbitMQ queue depth, Celery worker health, agent queue depth, vector DB latency, availability. | MUST | P9 |
| OBS-004 | Measurable SLIs with configurable SLO targets; targets are visibly distinguished from measured values. | MUST | P9 |
| OBS-005 | Configurable telemetry redaction; dashboards never expose secrets, confidential prompts, or personal information. | MUST | P9 |
| OBS-006 | One agent execution can be correlated across logs, tool invocations, model usage, and traces. | MUST | P9 |
| OBS-007 | Structured JSON logs with correlation IDs in every service from Phase 1 onward. | MUST | P1 |
| DIST-001 | Idempotency keys for workflow execution creation, agent task submission, approval completion, external write tools, PR creation, and integration callbacks. Fingerprints are persisted; same key and payload returns the original result; same key with a different payload returns `409`. Correctness relies on database constraints and transactions, never on Redis alone. | MUST | P4/P5 |
| DIST-002 | Transactional outbox for critical domain events: publisher, retries, publication state, deduplication, idempotent consumers with processed-event records. | MUST | P4/P8 |
| DIST-003 | Versioned domain event schemas with the envelope fields event ID, type, schema version, timestamp, organization ID, correlation ID, causation ID, producer, payload; documented partitioning and ordering; at-least-once delivery assumed. | MUST | P8 |
| DIST-004 | Retry policies with retryable/non-retryable classification, exponential backoff, jitter, timeouts, and metrics; unsafe external writes are never retried blindly. | MUST | P2+ |
| DIST-005 | Circuit breakers (CLOSED, OPEN, HALF_OPEN) for LLM providers, MCP servers, external APIs, and cloud integrations. | MUST | P2/P5 |
| DIST-006 | Separate dead-letter handling for Kafka events and task queues: inspection, failure reason, retry history, authorized and safety-validated manual replay. | MUST | P8 |
| DIST-007 | Saga across budget reservation, sandbox creation, repository preparation, agent execution, approval, external action, artifact storage, with meaningful compensations and honest handling of irreversible effects. | MUST | P8 |
| DIST-008 | Optimistic locking for workflow definitions, pessimistic locking for budget reservations, atomic approval transitions, race-free task execution, duplicate execution prevention. | MUST | P2/P5/P8 |
| DIST-009 | Documented consistency model: where ACID is required, where eventual consistency is acceptable, BASE read models, CAP trade-offs, source of truth per resource. | MUST | P0/P8 |
| DIST-010 | Django ORM optimization: `select_related`, `prefetch_related`, indexes, query-count tests, pagination, bulk operations, N+1 prevention. | MUST | P1+ |

## 9. Interface, API, data, security, and quality (UI, API, DATA, SEC, NFR, TEST)

| ID | Requirement | Priority | Phase |
|---|---|---|---|
| UI-001 | React, TypeScript, Vite, Tailwind CSS, shadcn/ui; original visual identity; professional dark mode with optional light mode; accessible contrast; keyboard navigation; consistent typography and components. | MUST | P1 |
| UI-002 | Loading, skeleton, empty, and error states for every data view. | MUST | P1 |
| UI-003 | Only implemented modules appear in navigation, and every control on a completed page works. | MUST | P1+ |
| UI-004 | Navigation information architecture from brief §23, introduced incrementally as modules ship. | MUST | P1–P11 |
| UI-005 | Overview dashboard built exclusively from real backend data. | MUST | P1+ |
| UI-006 | Execution detail view: status, live timeline, agent hierarchy, current node, tool invocations, retrieved sources, structured outputs, artifacts, tokens, cost, errors, approvals, duration. | MUST | P4 |
| UI-007 | Workflow editor: node library, canvas, configuration panel, input/output inspector, validation messages, execution controls, live visualization, version history. | MUST | P8 |
| UI-008 | Desktop-first workflow editing and code intelligence; dashboards remain usable on small screens. | SHOULD | P1+ |
| API-001 | Versioned REST APIs under `/api/v1`; OpenAPI schemas generated from code and published with the docs. | MUST | P1 |
| API-002 | Standardized errors as RFC 9457 problem details with stable error codes and correlation IDs. | MUST | P1 |
| API-003 | Request validation, pagination, filtering, and sorting. | MUST | P1 |
| API-004 | Correlation IDs accepted, generated when absent, propagated, logged, and returned (`X-Request-ID`). | MUST | P1 |
| API-005 | `Idempotency-Key` support on the side-effecting endpoints in DIST-001. | MUST | P4/P5 |
| API-006 | SSE for server-to-client execution streams; WebSocket only where bidirectional communication is required. | MUST | P4 |
| API-007 | Endpoint catalog from brief §24, implemented incrementally; deviations recorded in [docs/api](docs/api/conventions.md). | MUST | P1+ |
| DATA-001 | Documented PostgreSQL schema: keys, constraints, indexes, tenant ownership, retention, deletion behavior, optimistic locking fields, status transitions, Mermaid ER diagrams. | MUST | P0+ |
| DATA-002 | Each deployable component owns its persistent data; no shared database writes across independently deployed services. | MUST | P0+ |
| DATA-003 | Every schema change ships as a migration. | MUST | P1+ |
| SEC-001 | Secure password hashing (Argon2id); full JWT validation (signature, algorithm allowlist, issuer, audience, expiry, token type); revocation. | MUST | P1 |
| SEC-002 | RBAC, resource-level authorization, and organization isolation enforced in the backend; never only in the frontend. | MUST | P1 |
| SEC-003 | API rate limiting (authentication endpoints at minimum), request size limits, input validation, output validation. | MUST | P1 |
| SEC-004 | Secrets come from the environment or secret stores; credentials encrypted at rest (P5); nothing hardcoded. | MUST | P1/P5 |
| SEC-005 | Strict CORS allowlist; CSRF protection for cookie-authenticated endpoints; secure HTTP headers; HSTS in production. | MUST | P1 |
| SEC-006 | File upload restrictions and SSRF protection for every outbound fetch. | MUST | P3/P5 |
| SEC-007 | AI-specific controls: retrieved content, tool results, and repository content are untrusted; instructions are separated from data; permissions are enforced outside the LLM; every tool invocation is validated; credentials never enter prompts; agents cannot grant themselves permissions; configured sensitive operations need human approval; network destinations are restricted. | MUST | P4/P5 |
| SEC-008 | Audit trail with actor, actor type, organization, action, resource type and ID, timestamp, correlation ID, execution ID, outcome, approval reference, sanitized metadata. Application users cannot modify or delete audit events (API, ORM guard, database trigger). Integrity is verifiable; retention and limitations are documented. | MUST | P1 |
| SEC-009 | Dependency scanning, static analysis (Bandit), and container scanning (Trivy) in CI. | MUST | P1 |
| SEC-010 | Sensitive data redaction in logs, telemetry, and audit metadata. | MUST | P1+ |
| SEC-011 | No claims of SOC 2, ISO 27001, PCI DSS, GDPR, or other compliance unless independently established. | MUST | all |
| NFR-001 | Runs on Apple Silicon macOS, Linux ARM64 and AMD64, and Windows via WSL2 where practical; multi-architecture images where possible. | MUST | P1+ |
| NFR-002 | The default demo needs no dedicated GPU; optional GPU-enabled inference configuration. | MUST | P2+ |
| NFR-003 | Docker Compose profiles: core (default), enterprise, observability, cloud. Each profile only contains services that exist. | MUST | P1+ |
| NFR-004 | Health and readiness endpoints, graceful shutdown, configuration validation at startup. | MUST | P1+ |
| NFR-005 | Pinned dependencies and reproducible lockfiles (`uv.lock`, `pnpm-lock.yaml`); container base images pinned to explicit versions. | MUST | P1 |
| NFR-006 | Load and reliability benchmarks (Locust) at 10/50/100 concurrent users where hardware permits, with documented hardware, configuration, dataset, duration, throughput, P50/P95/P99, error rate, resource usage; infrastructure latency reported separately from model latency; no invented results. | MUST | P11 |
| NFR-007 | Kubernetes manifests and Helm charts (probes, resources, HPA, graceful shutdown, network policies, service accounts); Terraform modules for optional AWS deployment, never applied automatically. | MUST | P11 |
| NFR-008 | CI: backend lint, type check, tests; frontend lint and tests; image builds; integration tests; dependency and container scanning; Helm and documentation validation; PR checks; no automatic production deployment. | MUST | P1+ |
| NFR-009 | Engineering standards from brief §34: SOLID, explicit boundaries, type hints, structured schemas, centralized error handling, structured logging, migrations, configuration validation, API and event versioning; no god classes, silent exception handling, unbounded loops, global mutable execution state, unsafe shell execution, or placeholder code presented as complete. | MUST | all |
| TEST-001 | Backend tests: unit, integration, API, authentication, authorization, isolation, transactions, idempotency, concurrency, outbox, Kafka consumers, Celery tasks, retry, circuit breaker, saga compensation. | MUST | P1+ |
| TEST-002 | AI tests: state transitions, termination, structured output, tool calling, MCP, retrieval, reranking, citations, context budgets, memory isolation, fallback, prompt injection resistance, cost budgets, approval enforcement. | MUST | P2+ |
| TEST-003 | Frontend tests: components, workflow builder, authentication flow, approval flow, API error handling, real-time updates, Playwright end-to-end tests. | MUST | P1+ |
| TEST-004 | Security tests: cross-tenant access, unauthorized tool invocation, approval replay, modified approved arguments, credential leakage, path traversal, SSRF, malicious documents, malicious MCP responses, unauthorized external writes, duplicate sensitive operations. | MUST | P1+ |
| TEST-005 | At least 80% coverage of critical backend and orchestration logic, with behavioral tests rather than coverage-driven tests. | MUST | P1+ |
| TEST-006 | Integration tests use real PostgreSQL and the relevant real infrastructure; the behavior under test is never mocked away. | MUST | P1+ |

## 10. Demonstration scenarios (DEMO)

All demonstrations use synthetic data. Simulated model output is only produced by the labeled deterministic
demo provider; at least one path uses real local inference.

| ID | Scenario | Phase |
|---|---|---|
| DEMO-001 | **Agentic SDLC** — request a secure "update daily transaction limit" endpoint in the sample Django banking API; retrieve policies, analyze code, plan, implement in a sandbox, test, scan, review, document, show the diff, request approval, optionally open a PR, produce a report with cost/latency/tool/audit records. | P6 |
| DEMO-002 | **Enterprise RAG** — upload sample documentation, ask a question, compare strategies with citations and evaluation results. | P3/P7 |
| DEMO-003 | **Business workflow** — a Flowable approval process calls an AI agent and waits for a human decision. | P8 |
| DEMO-004 | **MCP tools** — connect the local MCP server, discover tools, run read-only tools, show approval enforcement for write tools. | P5 |
| DEMO-005 | **LLM provider failure** — retry, backoff, circuit breaker, approved fallback, continued execution, observability. | P2/P9 |
| DEMO-006 | **Distributed execution failure** — worker crash mid-workflow; checkpoints, safe retry, idempotency, event deduplication, recovery, compensation. | P8 |
| DEMO-007 | **Tenant security** — two organizations; agents cannot access the other organization's documents, embeddings, credentials, or execution history. | P1/P3/P5 |

## 11. Non-goals and constraints

- Production deployments performed by agents (only staging actions, unless a separately authorized integration is added).
- Any real banking system, customer data, or financial transaction.
- Automatic creation of billable cloud resources or automatic `terraform apply`.
- Reproducing the trained Self-RAG research model.
- Compliance certification claims.
- Introducing a dependency only because the brief mentions it: every technology needs a documented responsibility ([ARCHITECTURE.md §8](ARCHITECTURE.md#8-technology-responsibility-matrix)).

## 12. Verification and honesty rules

1. Never claim that a command, test, integration, benchmark, or deployment succeeded unless it was executed and verified.
2. Mark unverified integration assumptions explicitly in code comments and documentation.
3. Never hardcode dashboard metrics or present simulated AI output as real inference.
4. Never mark a feature complete before its acceptance criteria are met; blockers are documented with the exact error, affected component, likely cause, attempted resolutions, remaining limitations, and safe alternatives.
