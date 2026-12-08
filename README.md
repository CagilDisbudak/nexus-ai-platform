<p align="center">
  <img src="docs/assets/nexusai-mark.svg" alt="NexusAI" width="72" height="72" />
</p>

<h1 align="center">NexusAI</h1>

<p align="center"><strong>From business requirements to intelligent execution.</strong></p>

<p align="center">
  A self-hosted, multi-tenant enterprise platform for AI agents, knowledge, tools, and workflows —
  built with explicit security boundaries, real verification, and honest documentation.
</p>

---

> **Project status: all phases (0–11) are implemented.** [docs/completion-report.md](docs/completion-report.md)
> checks every completion criterion with its evidence: 20 are met and 3 are partially met.
>
> The partially met criteria were not run end to end with a real model:
> - the full Agentic SDLC run;
> - the model-based retrieval strategies and the LLM judge.
>
> Also outstanding:
> - **AWS:** the integrations are optional and untested against AWS ([docs/cloud/aws.md](docs/cloud/aws.md)).
> - **Load testing:** deferred, so no load numbers are published.
>
> This README describes only functionality that exists.

<p align="center">
  <img src="docs/assets/screenshots/02-overview.png" alt="NexusAI workspace overview with organization summary, AI gateway usage, and recent audit activity" width="900" />
</p>

## See it in action

Recorded from the running application with synthetic data and the deterministic model provider, which the
dashboard labels as simulated. To regenerate the recordings:

```sh
NEXUS_CAPTURE_GIFS=1 pnpm --dir apps/dashboard test:e2e readme-gifs && scripts/make-readme-gifs.sh
```

<table>
  <tr>
    <td width="50%"><img src="docs/assets/gifs/01-tour.gif" alt="Moving through the dashboard's areas with the icon rail and the contextual sub-navigation" /><br /><sub><b>A tour of the dashboard.</b> The icon rail opens each area, and the sub-navigation lists its pages.</sub></td>
    <td width="50%"><img src="docs/assets/gifs/02-command-palette.gif" alt="Opening the Playground from the command palette and streaming a response through the LLM gateway" /><br /><sub><b>The command palette (⌘K).</b> Jump to the Playground and stream a response through the gateway, with tokens, cost, and latency.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/gifs/03-knowledge-answer.gif" alt="Asking a knowledge base a question and receiving an answer with citations to the exact passages" /><br /><sub><b>Answers from your documents.</b> Each answer cites the passages it comes from.</sub></td>
    <td width="50%"><img src="docs/assets/gifs/04-approval.gif" alt="A security reviewer approving the exact, hash-bound action requested by an MCP tool call" /><br /><sub><b>The approval center.</b> A security reviewer approves the exact, hash-bound action. The requester cannot approve their own request.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/gifs/05-code-intelligence.gif" alt="Browsing an analyzed repository: code viewer, interactive code graph, and summary" /><br /><sub><b>Code intelligence.</b> A Tree-sitter analysis shown as files, the code graph, and a summary.</sub></td>
    <td width="50%"><img src="docs/assets/gifs/06-agents-and-skills.gif" alt="Agents with their run dialog, installed skills, and the MCP integrations page" /><br /><sub><b>Agents, skills, and MCP integrations.</b> Tools stay disabled until a person reviews them.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/gifs/07-language-and-theme.gif" alt="Switching the interface to Turkish and between dark and light themes" /><br /><sub><b>Interface options.</b> The interface switches between English and Turkish, and between dark and light themes.</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/24-rag-playground.png" alt="RAG Playground comparing retrieval strategies on one question" /><br /><sub><b>RAG Playground.</b> Retrieval strategies compared side by side on one question.</sub></td>
  </tr>
</table>

## Why NexusAI

Organizations want to connect documents, repositories, APIs, and business processes to AI agents without
giving up control. NexusAI is designed around that constraint:

- **Tenant isolation first.** Every resource belongs to an organization and workspace; isolation is enforced
  in the backend and proven by cross-tenant tests.
- **Security outside the model.** Authentication, authorization, tool policy, approvals, and budgets are
  deterministic code — never delegated to an LLM.
- **One responsibility per technology.** Django for the control plane, FastAPI + LangGraph for AI
  execution, Flowable for BPMN, Kafka for domain events, RabbitMQ/Celery for jobs, PostgreSQL as the source
  of truth ([technology matrix](ARCHITECTURE.md#8-technology-responsibility-matrix)).
- **Verifiable claims.** Tests run against real PostgreSQL; benchmarks and integrations are reported as
  measured or explicitly untested.

## What works today

| Area | Capabilities |
|---|---|
| LLM gateway | One API for local and cloud models through the LiteLLM SDK: LM Studio, Ollama, and OpenAI-compatible servers (verified with LM Studio), plus OpenAI, Anthropic, Gemini, and Bedrock (configured, not yet live-verified). JSON or streaming (SSE) responses, structured output, tool definitions, reasoning control |
| Routing and resilience | Model aliases with fallbacks, or routing by priority, latency, cost, or quality. A workspace's data classification is enforced before routing and before every fallback. Retries with backoff and jitter, circuit breakers, per-model rate limits |
| Budgets and usage | Organization and user budgets reserved before any provider call, safe under concurrency. Every request records tokens, cost (provider price or labeled operational estimate), latency, and time to first token |
| Model security | Provider credentials encrypted with AES-256-GCM and never returned. Provider URLs checked against SSRF. Gateway actions recorded in the control plane's audit trail |
| Simulated provider | A deterministic provider for offline development and resilience demonstrations, labeled `simulated` in every response, with fault injection |
| Knowledge bases | Upload PDF, DOCX, Markdown, text, HTML, and CSV (type checked from content, unsafe files rejected); background ingestion with live progress, retries, versions, and deduplication; fixed, recursive, token, Markdown-heading, code-aware, and parent-child chunking; local embeddings (sentence-transformers MiniLM on ONNX Runtime), no download at runtime |
| Retrieval strategies | Classic, Reranking (local cross-encoder), Multi-query, RAG-Fusion, Hybrid (Elasticsearch BM25 + Qdrant), Self-RAG-inspired (not the trained Self-RAG model), Corrective RAG (knowledge-base only), and GraphRAG (Neo4j entity graph) behind one interface; every hit re-checked in PostgreSQL; code-aware and parent-child chunking; source files as documents |
| RAG Playground and evaluations | Compare strategies side by side (passages, answers, citations, steps, latency, tokens, cost); datasets with relevant documents and expected evidence (import JSON/JSONL/CSV, bundled 30-question benchmark); evaluation runs in the worker with deterministic metrics (Precision@K, Recall@K, MRR, NDCG@K, evidence recall, citation correctness) and optional, labeled LLM-as-a-judge metrics; CSV/JSON exports that reproduce the results; `scripts/rag_eval.py` |
| Cited answers | Questions answered only from a workspace's documents, with citations to document, version, section, page, and passage. Generative answers go through the LLM gateway (permissions, budgets, data classification apply); extractive answers quote passages without a model. Unsupported questions get an explicit insufficient-evidence response; invented citations are removed |
| Agents | Versioned agents (system prompt, model, tools, sub-agents, skills, knowledge bases, memory, output schema, budgets); default Supervisor and Research agents; executions on LangGraph with PostgreSQL checkpoints, parallel sub-agents, and a live timeline in the dashboard |
| Reliable executions | Lifecycle state machine; iteration limits, deadlines, token and cost budgets, cancellation, pause, resume, and retry; a killed worker resumes from the last checkpoint without repeating completed side effects; idempotent submission with `Idempotency-Key` |
| Agent security | Agents act for their requester through short-lived delegation tokens limited to one workspace and the scopes they need; every tool call is re-authorized and audited; skills cannot grant tools; long-term memory is used only after a person approves it, and personal data is refused |
| MCP tools | Register MCP servers over Streamable HTTP (or operator-approved stdio commands), with write-only encrypted credentials and SSRF checks; tools are discovered, reviewed, and enabled one by one, and disabled again if the server changes them. A credential-free demo MCP server is included |
| Approvals | External writes, privileged, and destructive tools need a human approval of the exact action (hash-bound, single use, separation of duties, immutable history). Agents wait without holding a worker and resume after the decision |
| Visual workflows | React Flow editor with 21 node types (LLM, Agent, Supervisor, RAG, MCP Tool, HTTP Request, Condition, Switch, Parallel, Join, Human Approval, Delay, Transform, Notification, Error Handler, Subworkflow, Code Analysis, Sandbox Execution, Evaluation, Start, End); a constrained expression language (no `eval`); validation; optimistic locking; immutable versions; five templates (document approval, support escalation, security incident review, banking API change request, Agentic SDLC approval) |
| BPMN on Flowable | Published workflows compile to BPMN 2.0 (with diagram layout) and run on Flowable in a Spring Boot bridge; a Python worker executes every node with the starter's delegated permissions; runs survive restarts, recorded job outcomes prevent repeated side effects, retries with backoff (external writes never retry automatically), error edges, idempotent starts, pause, resume, and cancel; a bpmn-js viewer and live node states in the dashboard |
| Events and sagas | Transactional outbox for domain events, relayed to Kafka with an idempotent producer; the worker consumes approval decisions exactly once in effect (processed-event records), dead-letters events that keep failing, and replays them only on an authorized request; failed runs compensate recorded steps in reverse order and report effects that cannot be undone |
| Observability | OpenTelemetry traces across every service (one trace per agent execution, keyed by its ID), Prometheus metrics (HTTP, model calls, tokens, cost, time to first token, tools, retrieval, queues, Kafka lag, PostgreSQL, RabbitMQ, Qdrant), Grafana dashboards with SLIs against labeled SLO targets, Jaeger, and self-hosted Langfuse for generations, tools, and sessions; secrets and prompts are redacted before export |
| AWS (optional) | Amazon Bedrock models through the gateway (IAM role or Bedrock API key, region, live model discovery with capability mapping), Bedrock embeddings, Bedrock Agents and AgentCore Runtime/Memory adapters, least-privilege Terraform templates (never applied automatically); every integration marked tested or untested in [docs/cloud/aws.md](docs/cloud/aws.md) |
| Feature flags | Organization values with workspace overrides for Workflows, HTTP Request nodes (off by default), the RAG Playground, and Evaluations, enforced by the services and reflected in the navigation |
| Service accounts and invitations | Non-human principals with their own roles and API keys; invitation links that do not reveal whether an email is registered |
| Code intelligence | Connect a repository (sample, Git https URL, or archive); Tree-sitter analysis of Python, JavaScript, TypeScript, and Java into a code graph whose relationships are marked static or inferred; endpoints, models, tests, dependencies; interactive graph, impact analysis, semantic code search, summaries with documented limitations |
| Sandboxes | Agent code changes, tests, and Bandit scans run in hardened, network-less, non-root containers started through a restricted Docker proxy; one sandbox per execution, with recorded runs and diffs |
| Agentic SDLC | Code Intelligence, Architect, Developer, QA, Security, Reviewer, and Documentation agents led by an SDLC agent; plan and change approvals in the approval center; exactly one pull request on the demo code host even under retries; a factual execution report |
| Skills | `SKILL.md` packages with validation, warnings for suspicious instructions, immutable semantic versions, and a bundled catalog; scripts are stored for review and never executed |
| Tenant-safe retrieval | Every vector query carries the organization and workspace filter in Qdrant, and every hit is re-checked in PostgreSQL; cross-tenant tests prove isolation |
| Authentication | Registration and login (Argon2id), RS256 access tokens bound to server-side sessions, rotating refresh tokens with reuse detection, logout, session management, password change that revokes other sessions, JWKS endpoint, rate limiting |
| Tenancy | Organizations with a default workspace, memberships, workspaces with data classification |
| Access control | Eight system roles, granular `resource:action` permissions, organization- and workspace-scoped role assignments, escalation prevention, last-administrator protection, platform administrators without implicit tenant access |
| API keys | Personal keys with scopes limited to the owner's permissions, optional workspace binding, expiry, revocation; secrets stored as keyed hashes |
| Audit | Append-only audit trail (API, ORM guard, PostgreSQL trigger), keyed integrity hashes, redaction, retention purge, filtered queries |
| Deployment | Docker Compose profiles for development (core, enterprise, observability) and a Helm chart for Kubernetes: hardened pods, probes, rolling updates, HPAs, PodDisruptionBudgets, and default-deny network policies ([docs/operations/kubernetes.md](docs/operations/kubernetes.md), ADR-0044) |
| Platform | Structured JSON logs with correlation IDs, RFC 9457 problem details, OpenAPI schema, health probes, hardened containers, CI with security scanning |
| Dashboard | Icon rail with contextual sub-navigation, a command palette (⌘K), light and dark themes, an English and Turkish interface, and an overview built from live platform data (ADR-0045). Sign-in, onboarding, organization and workspace switching, members and roles, workspaces, API keys, audit log, sessions and security settings; model providers and models, a streaming Playground, LLM usage and budgets; knowledge bases with uploads, ingestion progress, versions, chunks, and an Ask panel with clickable citations; agents, executions with a live timeline and controls, skills, and memory review; MCP integrations and tool review, the approval center, service accounts, and invitations; repositories with a Monaco code viewer, code graph, impact, search, and summary; the SDLC workspace (stages, sandbox files, diff, tests, security findings, plan, report) |

### Screenshots

Captured from the running application with synthetic data
(`NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots` regenerates them). The
Playground, knowledge answers, and agent executions are real output from a local model (Qwen 3.6 35B-A3B in LM
Studio).

Those model-based screenshots and the workflow screenshots still show the previous dashboard frame. Every other
screenshot shows the current design.

<table>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/26-workflow-editor.png" alt="Workflow editor with a node library, a React Flow canvas of a payment exception review, and the Human Approval node's configuration" /><br /><sub>Workflow editor: node library, canvas, validation, and node configuration</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/27-workflow-run.png" alt="Workflow run waiting for a finance review, with completed nodes highlighted and the Flowable activity timeline" /><br /><sub>A run on Flowable waiting for its human approval, with live node states</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/24-rag-playground.png" alt="RAG Playground comparing Classic, Reranking, Hybrid, and GraphRAG on one question" /><br /><sub>RAG Playground: strategies side by side with passages, latency, and cost</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/25-evaluation-run.png" alt="Evaluation run summary with Precision, Recall, MRR, NDCG, evidence recall, and citation correctness per strategy" /><br /><sub>Evaluation run on the bundled benchmark: deterministic metrics per strategy</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/21-repository-files.png" alt="Repository file tree with a read-only code viewer and analysis counts" /><br /><sub>Repositories analyzed with Tree-sitter: files, symbols, and relationships</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/22-code-graph.png" alt="Interactive file-level code graph with static and inferred relationships" /><br /><sub>Code graph: static (verified) and inferred relationships kept apart</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/23-repository-summary.png" alt="Repository summary with languages, endpoints, models, dependencies, and documented analysis limitations" /><br /><sub>Repository summary computed from the analysis, with its documented limitations</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/20-agent-waiting-for-approval.png" alt="An agent execution waiting for a human approval before notifying a customer, with its live timeline and tool calls" /><br /><sub>An agent waits for a human approval before an external write, without holding a worker</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/19-approval.png" alt="Approval request with the exact arguments, the action hash, and separation of duties" /><br /><sub>Approval center: the exact action and its hash; the requester cannot approve</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/18-mcp-server.png" alt="MCP server with discovered tools, risk categories, untrusted descriptions, and review state" /><br /><sub>MCP servers: tools stay disabled until a person reviews their risk category</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/14-agent-execution.png" alt="A Supervisor agent execution that delegated to two Research agents, with the answer, live timeline, usage, sub-agents, and the saved report" /><br /><sub>A multi-agent execution: Supervisor → two Research agents → saved report, with a live timeline</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/15-agents.png" alt="Agents page with the default Research and Supervisor agents, their tools, and run buttons" /><br /><sub>Versioned agents with their tools and sub-agents</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/16-skills.png" alt="Installed skills with versions, requested tools, and security classification" /><br /><sub>Skills: versioned instruction packages that can ask for tools but never grant them</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/17-memory.png" alt="Memory page with a review queue for agent proposals and approved memories" /><br /><sub>Long-term memory: agents propose, people approve</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/13-knowledge-answer.png" alt="Question answered from a knowledge base by a local model, with clickable citations to the exact passages" /><br /><sub>Answers from your documents, with citations to the exact passages</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/12-knowledge-base.png" alt="Knowledge base with ready documents, embedding model, chunking settings, and upload area" /><br /><sub>Knowledge base: uploads, ingestion status, embedding and chunking settings</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/10-playground.png" alt="Playground streaming a real answer from a local LM Studio model with token usage, a labeled cost estimate, and latency" /><br /><sub>Playground: a real local model, with tokens, labeled cost estimate, and latency</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/09-model-providers.png" alt="Model providers and models with circuit state, data classification, capabilities, and pricing" /><br /><sub>Model providers and models with circuit state and data classification</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/11-llm-usage.png" alt="LLM usage with provider cost and local estimates reported separately, and budgets" /><br /><sub>LLM usage and budgets; provider charges and local estimates kept apart</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/07-audit-log.png" alt="Append-only audit log with filters" /><br /><sub>Append-only audit log with filters</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/03-team-members.png" alt="Team members with organization- and workspace-scoped roles" /><br /><sub>Team members with organization- and workspace-scoped roles</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/06-api-keys.png" alt="Scoped personal API keys" /><br /><sub>Scoped personal API keys</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/screenshots/05-roles-and-permissions.png" alt="Role and permission matrix" /><br /><sub>System roles and the permission matrix</sub></td>
    <td width="50%"><img src="docs/assets/screenshots/04-workspaces.png" alt="Workspaces with data classification" /><br /><sub>Workspaces, each with its own data classification</sub></td>
  </tr>
</table>

## Architecture

```mermaid
flowchart LR
    browser["Browser"] --> edge["Edge (NGINX)"]
    client["API clients<br/>(API keys)"] --> edge
    edge --> dash["Dashboard<br/>(React SPA, NGINX)"]
    edge --> cp["Control plane<br/>(Django + DRF)"]
    edge -- "/api/v1/llm, model APIs" --> gw["LLM gateway<br/>(FastAPI + LiteLLM SDK)"]
    edge -- "/api/v1/knowledge" --> ke["Knowledge engine<br/>(FastAPI)"]
    gw -- "authorize caller,<br/>deliver audit events" --> cp
    ke -- "authorize, audit" --> cp
    ke -- "generative answers<br/>(caller's credential)" --> gw
    ke -- "jobs" --> mq[["RabbitMQ"]] --> kw["Knowledge worker<br/>(Celery, ONNX embeddings)"]
    edge -- "/api/v1/agents (SSE)" --> ae["Agent engine<br/>(FastAPI)"]
    edge -- "/api/v1/integrations" --> hub["MCP hub<br/>(FastAPI, MCP SDK)"]
    hub -- "authorize, approvals, audit" --> cp
    aw -- "MCP tool calls<br/>(delegation token)" --> hub
    hub -- "Streamable HTTP / stdio" --> mcp["MCP servers<br/>(demo service desk, GitHub, …)"]
    aw -- "code and sandbox tools" --> sr["Sandbox runner<br/>(FastAPI)"]
    sr -- "restricted Docker API" --> dp["Docker proxy"] --> sb[["Sandboxes<br/>(no network, non-root)"]]
    sr --> pg
    hub --> pg
    ae -- "authorize, delegation tokens, audit" --> cp
    ae -- "executions" --> mq --> aw["Agent worker<br/>(Celery, LangGraph)"]
    aw -- "model calls<br/>(delegation token)" --> gw
    aw -- "knowledge search" --> ke
    aw --> pg
    ae --> pg
    cp --> pg[("PostgreSQL 18<br/>nexus_control · nexus_gateway · nexus_knowledge · nexus_agents · nexus_integrations · nexus_sandbox")]
    gw --> pg
    ke --> pg
    kw --> pg
    ke --> qd[("Qdrant<br/>vectors")]
    kw --> qd
    kw --> s3[("SeaweedFS (S3)<br/>uploaded files")]
    cp --> redis[("Redis 8<br/>rate limits")]
    gw --> models["Local models (LM Studio, Ollama)<br/>and cloud providers"]
```

The LLM gateway and the knowledge engine own their databases and never decide who a caller is: they forward
the caller's credential to the control plane's internal authorization API and deliver audit events through a
transactional outbox ([ADR-0014](docs/adr/0014-service-to-service-authorization-and-audit.md)). Ingestion runs
as idempotent background jobs ([ADR-0018](docs/adr/0018-knowledge-ingestion-pipeline.md)); retrieval is
tenant-scoped in Qdrant and re-checked in PostgreSQL ([ADR-0019](docs/adr/0019-qdrant-vector-retrieval.md)).
Agent executions run in workers with LangGraph checkpoints in PostgreSQL and act for their requester through
delegation tokens ([ADR-0022](docs/adr/0022-agent-engine-ownership-and-delegated-authorization.md),
[ADR-0023](docs/adr/0023-agent-execution-engine.md)). Every MCP tool call goes through the hub's policy check, and
sensitive actions wait for a human approval of the exact action ([ADR-0026](docs/adr/0026-mcp-integration-hub.md),
[ADR-0028](docs/adr/0028-approval-center.md)).

The full target architecture — seven logical planes, deployment units, data ownership, and consistency
model — is described in [ARCHITECTURE.md](ARCHITECTURE.md). Key decisions are recorded as
[architecture decision records](docs/adr/README.md).

## Quick start

**Prerequisites:** Docker with Docker Compose v2 (about 2 GB of free memory for the core environment) and
`make`. No cloud account or API key is required.

```sh
git clone <repository-url> nexus-ai-platform && cd nexus-ai-platform
make up          # creates .env with generated secrets, builds images, starts the core environment
make up-enterprise  # optional: adds Elasticsearch, Neo4j, Kafka, and Flowable workflows (~4 GB more memory)
make up-observability  # optional: adds OpenTelemetry, Prometheus, Grafana, Jaeger, and Langfuse (~4.5 GB)
```

Open <http://localhost:8300>, create an account, and create your first organization. Interactive API
documentation is available at <http://localhost:8300/api/v1/docs> (control plane) and
<http://localhost:8300/api/v1/llm/docs> (LLM gateway), <http://localhost:8300/api/v1/knowledge/docs>
(knowledge engine), <http://localhost:8300/api/v1/agents/docs> (agent engine), and
<http://localhost:8300/api/v1/integrations/docs> (MCP hub).

| Service | Address |
|---|---|
| Dashboard and API (edge) | <http://localhost:8300> |
| Control plane (direct, development) | <http://127.0.0.1:8301> |
| LLM gateway (direct, development) | <http://127.0.0.1:8302> |
| Knowledge engine (direct, development) | <http://127.0.0.1:8303> |
| Agent engine (direct, development) | <http://127.0.0.1:8304> |
| MCP hub / demo MCP server (direct, development) | <http://127.0.0.1:8306> / <http://127.0.0.1:8307/mcp> |
| Sandbox runner (direct, development) | <http://127.0.0.1:8308> |
| RabbitMQ / Qdrant / object storage (S3) | `127.0.0.1:56372` / `127.0.0.1:56333` / `127.0.0.1:56390` |
| PostgreSQL / Redis | `127.0.0.1:55432` / `127.0.0.1:56379` |

Ports are configurable in `.env`. `make down` stops the environment; data volumes are kept. The generated
`.env` raises the registration rate limit to 60 per hour because every local request reaches the API from
the same Docker gateway address; the secure default outside `.env` is 5 per hour.

### Use a local model

1. Start the server in LM Studio (or run Ollama) on the host and load a model.
2. In the dashboard, open **Model providers → Add provider** and choose LM Studio. The gateway runs in Docker,
   so the default URL is `http://host.docker.internal:1234/v1`, not `localhost`.
3. Use **Discover models** to add a model, then open the **Playground**.

Without a local model, add the built-in deterministic provider: it works offline and labels every response as
simulated.

To try agents: open **Agents → Install default agents**, then run the **Supervisor** with a question about a
document in one of your knowledge bases. Agents call tools, so register the model with tool support enabled.
The execution page streams the timeline as the Supervisor delegates to the Research agent.

To try MCP tools and approvals: open **Integrations → Add server**, choose Streamable HTTP with
`http://mcp-demo-server:8000/mcp`, then review and enable tools. Calling `notify_customer` (an external write) creates
an approval request; a second member with the Security Reviewer role approves it in the **Approval center**.

To try retrieval strategies and evaluations: open **Evaluations → Install the banking policies sample** (a knowledge
base of synthetic policies and 30 labeled questions), wait until its documents are ready, start a run with several
strategies, and open it for per-strategy metrics, per-question results, and CSV/JSON exports. **Knowledge → RAG
Playground** compares strategies on one question. With `make up-enterprise`, Hybrid and GraphRAG become available and
Neo4j Browser (<http://127.0.0.1:8309>) shows the code graph of indexed repositories.

To try workflows (enterprise profile): open **Workflows → New workflow**, start from a template or a blank canvas, add
nodes from the library, connect them, save, and **Publish** (the workflow compiles to BPMN and deploys to Flowable).
**Run** asks for the inputs; the run page shows each node's state and the engine's timeline, and Human Approval nodes
wait for a decision in the **Approval center**. **Settings → Feature flags** turns modules on or off per workspace.

To try observability: `make up-observability`, run an agent, then open Grafana (<http://127.0.0.1:8313>, user `admin`,
password `NEXUS_GRAFANA_ADMIN_PASSWORD` from `.env`), Jaeger (<http://127.0.0.1:8315>, search the execution ID as the
trace ID), or Langfuse (<http://127.0.0.1:8312>, `admin@nexusai.local` / `NEXUS_LANGFUSE_ADMIN_PASSWORD`).
`uv run python scripts/verify_observability.py` checks the correlation end to end.

To try code intelligence and the Agentic SDLC: open **Repositories → Connect repository** and choose the bundled
banking API sample, explore its files, graph, and summary, then **Agents → Install SDLC agents** and run
**Agentic SDLC** on the repository with a tool-capable model. The SDLC lead asks for approval of its plan and of the
exact pull request patch.

To grant yourself platform administration (an installation-level role without tenant data access):

```sh
docker compose exec control-plane nexus-control-plane create_platform_admin --email you@example.com
```

## Development

```sh
make install     # uv sync + pnpm install from lockfiles
make dev-api     # Django on the host (port 8301) against the Compose databases
make dev-gateway # LLM gateway on the host (port 8302) against the Compose database and control plane
make dev-knowledge         # knowledge engine API on the host (port 8303) against the Compose services
make dev-knowledge-worker  # ingestion worker on the host
make dev-agents            # agent engine API on the host (port 8304) against the Compose services
make dev-agents-worker     # agent execution worker on the host
make dev-hub               # MCP hub API on the host (port 8306) against the Compose services
make dev-web     # Vite dev server (port 8305) proxying /api to the control plane and gateway
make check       # lint, type checks, tests, build, OpenAPI drift check
make help        # all targets
```

| Path | Contents |
|---|---|
| `apps/control-plane` | Django control plane (`nexus_control`: `accounts`, `tenancy`, `iam`, `audit`, `common`) |
| `apps/dashboard` | React + TypeScript dashboard |
| `services/llm-gateway` | LLM gateway (`nexus_gateway`: providers, routing, resilience, budgets, usage) |
| `services/knowledge-engine` | Knowledge engine (`nexus_knowledge`: ingestion, chunking, embeddings, retrieval, cited answers) |
| `services/agent-engine` | Agent engine (`nexus_agents`: agents, skills, LangGraph executions, tools, memory) |
| `services/mcp-hub` | MCP integration hub (`nexus_hub`: servers, tool policies, approvals, audited tool calls) |
| `services/mcp-demo-server` | Credential-free demonstration MCP server (`nexus_mcp_demo`), including demo code hosting |
| `services/sandbox-runner` | Sandbox runner (`nexus_sandbox`: isolated containers, files, tests, scans, diffs) |
| `examples/banking-api` | Sample Django banking API with synthetic data for the Agentic SDLC demonstration |
| `examples/rag-benchmark` | Synthetic policy corpus of a fictional bank and 30 labeled questions for RAG evaluations (also the SDLC demo's policy knowledge base) |
| `skills` | Bundled example skills offered by the skill catalog |
| `packages/nexus-service` | Shared FastAPI building blocks (request context, problem details, authorization, audit outbox) |
| `packages/nexus-common` | Shared Python utilities (UUIDv7, structured logging, redaction) |
| `packages/nexus-testing` | Shared pytest plugin (real PostgreSQL via Testcontainers) |
| `infrastructure/docker` | Edge NGINX configuration, PostgreSQL provisioning |
| `docs` | ADRs, architecture, API conventions and OpenAPI schema, security |

## Testing

| Suite | Command | Notes |
|---|---|---|
| Backend | `make test-backend` | Pytest on real PostgreSQL 18 (Testcontainers, or `NEXUS_DATABASE_URL` / `NEXUS_GATEWAY_DATABASE_URL`). Control plane: authentication, authorization, cross-tenant isolation, concurrency, audit immutability. Gateway: routing and fallback, circuit breakers, concurrent budget reservations, data classification, LiteLLM over real HTTP. Knowledge engine (real Qdrant; SeaweedFS for S3): extraction, chunking, ingestion failures and retries, versions, cross-tenant retrieval, cited answers; opt-in run with the real embedding model (`NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1`). Agent engine (real checkpointer): multi-agent runs, crash and resume without repeated side effects, limits, controls, idempotency, tool permissions, skills, memory approval, SSE ordering, MCP tools with approvals. MCP hub: discovery, review, rug pulls, SSRF, credentials, approvals, real stdio and Streamable HTTP. Control plane approvals: hash binding, separation of duties, replay, immutability. Coverage gate 80% |
| Frontend | `make test-frontend` | Vitest + Testing Library (API client token refresh, route guards, forms) |
| End-to-end | `make test-e2e` | Playwright against the running stack: onboarding (register → organization → workspace → members → sign out) the gateway flow (simulated provider → model → streamed Playground answer → usage), the knowledge flow (create knowledge base → upload → ready → cited answer → insufficient evidence), the agents flow (default agents → skill catalog and validation → memory → execution with a live timeline), and the integrations flow (MCP server → tool review → read-only call → approval with separation of duties → single-use approved call), the repositories flow, and the RAG evaluation flow (benchmark → four-strategy run → JSON export → playground). An opt-in spec runs the gateway flow against a real LM Studio model (`NEXUS_E2E_LM_STUDIO_URL`, `NEXUS_E2E_LM_STUDIO_MODEL`) |
| Security | `make security` | Bandit and Trivy |

## Security model

Passwords use Argon2id; access tokens are short-lived RS256 JWTs bound to revocable sessions; refresh tokens
rotate and live in `HttpOnly`, `SameSite=Strict` cookies; API keys are hashed and scope-limited; every query
on tenant data is scoped to the caller's organization; audit events are append-only. Model provider
credentials are encrypted with AES-256-GCM and never returned, and the LLM gateway authorizes every call
through the control plane and enforces each workspace's data classification before routing. Agents act only
through delegation tokens limited to their requester's current permissions in one workspace; every tool call
is re-authorized and audited. Details:
[identity and access](docs/security/identity-and-access.md), [security policy](SECURITY.md).
NexusAI makes no regulatory compliance claims.

## Roadmap

| Phase | Theme | Status |
|---|---|---|
| 0 | Architecture and planning | Done |
| 1 | Foundation: identity, tenancy, RBAC, audit, dashboard shell, CI | Done |
| 2 | LLM gateway (LiteLLM, local models via LM Studio/Ollama, budgets, fallbacks) | Done |
| 3 | Knowledge engine (ingestion, embeddings, Qdrant, cited RAG) | Done |
| 4 | Agent engine (LangGraph, checkpoints, skills, live timeline) | Done |
| 5 | MCP integration hub and human approvals | Done |
| 6 | Code intelligence and the Agentic SDLC demonstration | Done (live model run deferred) |
| 7 | Advanced RAG strategies and evaluation lab | Done (model-based strategies not verified with a real model) |
| 8 | Visual workflows, Kafka events, Flowable BPMN, sagas | Done |
| 9 | Observability (OpenTelemetry, Prometheus, Grafana, Langfuse) | Done |
| 10 | Optional AWS integration (Bedrock, AgentCore) | Done (untested against AWS) |
| 11 | Kubernetes, Helm, load testing, release | Planned |

Acceptance criteria for every phase are listed in [ROADMAP.md](ROADMAP.md); current work is tracked in
[TASKS.md](TASKS.md).

## Known limitations

- Observability and the enterprise profile together exceed the 12 GB development VM; they were verified separately.
  LangSmith export is configured but not verified against a live account.
- Workflow runs act for the person who started them; a run started from a browser session stops when that session
  ends, so long unattended runs should be started with an API key. Service accounts cannot start runs yet. Kafka runs
  as a single node without authentication on the internal network (development only). External jobs are polled
  (about one second of latency per node), and a hub approval is re-checked every 15 seconds.
- The model-based retrieval strategies (Multi-query, RAG-Fusion, Self-RAG-inspired, Corrective) and the LLM-as-a-judge
  metrics are tested with a fake gateway, not with a real model: no small local model was available on the
  development machine. GraphRAG uses a heuristic, model-free entity extractor (labeled as such); its recall on the
  bundled benchmark is lower than dense retrieval (see ROADMAP Phase 7). Evaluations share the knowledge worker with
  ingestion.
- The full Agentic SDLC run with a real model was not completed on the development machine (a 20 GB local model,
  the 12 GB Docker VM, and other applications exceeded 32 GB of memory). It is covered by engine tests and live
  infrastructure checks.
- Sandboxes are a single-tenant isolation boundary (hardened containers through a restricted Docker proxy); public
  multi-tenant use requires gVisor, Kata, Firecracker, or a dedicated sandbox host (ADR-0030). Static analysis is
  conservative and documents its limitations; inferred relationships are labeled as such.
- MCP integrations other than the demo server (for example GitHub's remote MCP server) can be registered with a
  credential but have not been verified against live accounts. Agents notice approval decisions within 5 seconds.
- After a worker crash, an execution is taken over once its heartbeat is stale (about two minutes by default).
  Sub-agents run inside their parent's worker. Memory recall uses full-text search, not embeddings.
- Scanned PDFs without a text layer are rejected (no OCR). The default embedding model is English-only.
- The OpenAI, Anthropic, Gemini, and Bedrock providers are configured through LiteLLM but have not been
  verified against live accounts. Local inference was verified with LM Studio.
- Circuit-breaker and latency state is kept per gateway process. Shared state for several replicas is
  not implemented. Response caching is not implemented yet.
- Adding a member directly by email still reveals whether the email is registered; invitation links avoid this.
- Email verification and password reset require a notification service (planned).
- Audit integrity hashes detect modified rows but not deletion by a database superuser; export to write-once
  storage is not implemented.
- The enterprise profile (Kafka, Elasticsearch, Neo4j, Flowable) needs about 4 GB more memory than the core
  environment.
- **Kubernetes chart:**
  - It covers the core services only.
  - Network policies need a CNI that enforces them, and egress is not restricted.
  - The sandbox runner needs a Docker Engine or gVisor/Kata.
- **Not implemented:** OIDC single sign-on and PostgreSQL row-level security. Both were evaluated as follow-ups
  ([hardening evaluation](docs/security/hardening-evaluation.md)).
- **Load testing:** not measured. See [docs/operations/load-testing.md](docs/operations/load-testing.md).

## Contributing

Contributions are welcome — please read [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as
described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) for original NexusAI code. Third-party dependencies remain under their own licenses. The license inventory is in
[docs/legal/third-party.md](docs/legal/third-party.md).
