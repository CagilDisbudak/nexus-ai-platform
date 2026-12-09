<div align="center">

<img src="docs/assets/nexusai-mark.svg" alt="NexusAI" width="80" height="80" />

# NexusAI

**From business requirements to intelligent execution.**

A self-hosted, multi-tenant platform for AI agents, knowledge, tools, and business workflows.
Security lives in code, not in the prompt.

[![License: MIT](https://img.shields.io/badge/license-MIT-0f172a)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-0f172a?logo=python&logoColor=white)
![React + TypeScript](https://img.shields.io/badge/react-typescript-0f172a?logo=react&logoColor=white)
![Docker Compose](https://img.shields.io/badge/docker-compose-0f172a?logo=docker&logoColor=white)
![Helm](https://img.shields.io/badge/kubernetes-helm-0f172a?logo=helm&logoColor=white)

[Quick start](#quick-start) · [Features](#features) · [Architecture](#architecture) ·
[Documentation](#documentation) · [Project status](#project-status)

<br />

<img src="docs/assets/screenshots/02-overview.png" alt="The NexusAI workspace overview: live platform flow, pending decisions, gateway traffic, and recent activity" width="900" />

</div>

---

## Why NexusAI

Teams want AI agents that work on real documents, code, APIs, and processes, without handing control to a language
model. NexusAI is built on that constraint.

- **Tenant isolation first.** Every resource belongs to an organization and a workspace. Cross-tenant tests check every
  endpoint.
- **Deterministic guardrails.** Authentication, authorization, tool policy, budgets, and approvals are plain code. An
  LLM never decides them.
- **Humans approve what matters.** External writes and destructive tools wait for a person to approve the exact,
  hash-bound action.
- **Local-first.** It runs fully offline with LM Studio or Ollama. Cloud providers and AWS are optional.
- **Honest claims.** Tests run against real PostgreSQL. Anything not verified is labeled as such.

## See it in action

Four short recordings of the running application. The numbered caption at the top of each recording says what is
happening.

### 1. Ask your own documents

Upload policies, contracts, or manuals, then ask a question. A local model answers using only the retrieved passages,
and each statement links to its source.

<img src="docs/assets/gifs/01-ask-your-documents.gif" alt="Asking a knowledge base how long a refund takes; a local model answers with numbered citations, and clicking a citation highlights the source passage" width="100%" />

### 2. A person approves what tools do

A tool call that writes outside the platform (here, notifying a customer) is held until a reviewer decides. The
reviewer sees the exact tool, arguments, and action hash. The requester cannot approve their own request, and the
decision is recorded permanently.

<img src="docs/assets/gifs/02-human-approval.gif" alt="A security reviewer opens a pending approval, reviews the exact arguments and hash, approves it with a comment, and the decision appears in the history" width="100%" />

### 3. Talk to any model through one gateway

Press ⌘K to jump to the Playground, then chat with a model. The gateway applies permissions, budgets, and data rules
to every call and records its tokens, cost, and latency.

<img src="docs/assets/gifs/03-model-playground.gif" alt="Opening the Playground from the command palette and receiving a streamed answer from a local Qwen model, with tokens, cost, and latency" width="100%" />

### 4. Understand a codebase

Connect a repository to get its files, an interactive code graph, and a summary of its endpoints, models, and tests.

<img src="docs/assets/gifs/04-code-intelligence.gif" alt="Opening a file in an analyzed repository, exploring the code graph, and reading the summary of API endpoints" width="100%" />

<sub>Recorded from the running application with synthetic data and a local model (Qwen 3.6 35B-A3B in LM Studio). Model
waits are shortened in the recordings. The cursor and captions are drawn on top of the page for the recording.</sub>

<details>
<summary><b>More screenshots</b> (agents, workflows, RAG, governance)</summary>
<br />

| | |
|---|---|
| <img src="docs/assets/screenshots/14-agent-execution.png" alt="Multi-agent execution" /><br /><sub>A Supervisor delegates to two Research agents, with a live timeline</sub> | <img src="docs/assets/screenshots/20-agent-waiting-for-approval.png" alt="Agent waiting for approval" /><br /><sub>An agent waits for approval without holding a worker</sub> |
| <img src="docs/assets/screenshots/26-workflow-editor.png" alt="Workflow editor" /><br /><sub>Visual workflow editor with 21 node types</sub> | <img src="docs/assets/screenshots/27-workflow-run.png" alt="Workflow run" /><br /><sub>A workflow running on Flowable, with live node states</sub> |
| <img src="docs/assets/screenshots/24-rag-playground.png" alt="RAG Playground" /><br /><sub>Retrieval strategies compared side by side</sub> | <img src="docs/assets/screenshots/25-evaluation-run.png" alt="Evaluation run" /><br /><sub>Retrieval metrics per strategy: Precision, Recall, MRR, and NDCG</sub> |
| <img src="docs/assets/screenshots/10-playground.png" alt="Playground" /><br /><sub>Playground with a real local model: tokens, cost estimate, latency</sub> | <img src="docs/assets/screenshots/13-knowledge-answer.png" alt="Knowledge answer" /><br /><sub>A generative answer with citations</sub> |
| <img src="docs/assets/screenshots/18-mcp-server.png" alt="MCP server" /><br /><sub>MCP server tools with risk categories and review state</sub> | <img src="docs/assets/screenshots/22-code-graph.png" alt="Code graph" /><br /><sub>Code graph with static and inferred relationships</sub> |
| <img src="docs/assets/screenshots/09-model-providers.png" alt="Model providers" /><br /><sub>Model providers with circuit state and data classification</sub> | <img src="docs/assets/screenshots/11-llm-usage.png" alt="LLM usage" /><br /><sub>Usage and budgets, with provider cost and estimates kept apart</sub> |
| <img src="docs/assets/screenshots/05-roles-and-permissions.png" alt="Roles and permissions" /><br /><sub>Eight system roles and the permission matrix</sub> | <img src="docs/assets/screenshots/07-audit-log.png" alt="Audit log" /><br /><sub>Append-only audit log with integrity hashes</sub> |

</details>

## Features

<table>
  <tr>
    <td width="33%" valign="top">
      <h4>🧠 LLM gateway</h4>
      One API for local and cloud models (LiteLLM). Fallbacks, routing, circuit breakers, budgets reserved before every
      call, and data-classification enforcement.
    </td>
    <td width="33%" valign="top">
      <h4>📚 Knowledge and RAG</h4>
      Ingestion of PDF, DOCX, Markdown, HTML, and CSV. Answers cite their sources. Eight retrieval strategies, a RAG
      Playground, and an evaluation lab.
    </td>
    <td width="33%" valign="top">
      <h4>🤖 Agents</h4>
      Versioned multi-agent executions on LangGraph. Checkpoints let a crashed worker resume without repeating side
      effects. Skills, reviewed memory, and a live timeline.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🔌 MCP tools and approvals</h4>
      Every MCP tool is discovered, risk-reviewed, and enabled one by one. External writes wait for a single-use,
      hash-bound approval with separation of duties.
    </td>
    <td valign="top">
      <h4>🔀 Workflows</h4>
      A React Flow editor with 21 node types that compiles to BPMN on Flowable. Kafka domain events, sagas with
      compensation, and idempotent jobs.
    </td>
    <td valign="top">
      <h4>🧬 Code intelligence and SDLC</h4>
      Tree-sitter code graphs, impact analysis, and semantic search. SDLC agents change code in network-less sandboxes,
      run the tests, and open exactly one pull request.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🛡️ Identity and governance</h4>
      Argon2id, RS256 sessions, rotating refresh tokens, scoped RBAC, API keys, service accounts, and an append-only
      audit trail.
    </td>
    <td valign="top">
      <h4>📈 Observability</h4>
      OpenTelemetry traces keyed by execution ID, Prometheus, Grafana SLO dashboards, Jaeger, and self-hosted Langfuse.
      Secrets and prompts are redacted before export.
    </td>
    <td valign="top">
      <h4>☁️ Deployment</h4>
      Docker Compose profiles for development and a hardened Helm chart for Kubernetes. Optional Amazon Bedrock and
      AgentCore adapters.
    </td>
  </tr>
</table>

## Quick start

**You need** Docker with Compose v2 (about 2 GB of free memory) and `make`. No cloud account or API key is needed.

```sh
git clone https://github.com/CagilDisbudak/nexus-ai-platform.git && cd nexus-ai-platform
make up        # generates .env with secrets, builds the images, and starts the core stack
```

Open **<http://localhost:8300>**, create an account and an organization, and you are in. `make down` stops everything
and keeps your data.

| Optional profile | Adds | Extra memory |
|---|---|---|
| `make up-enterprise` | Elasticsearch (hybrid search), Neo4j (GraphRAG), Kafka, Flowable workflows | ~4 GB |
| `make up-observability` | OpenTelemetry, Prometheus, Grafana, Jaeger, Langfuse | ~4.5 GB |

<details>
<summary><b>Connect a local model</b> (LM Studio or Ollama)</summary>
<br />

1. Start the LM Studio server (or Ollama) on the host and load a model.
2. Open **Models → Model providers → Add provider** and choose LM Studio.
   - The gateway runs in Docker, so the URL is `http://host.docker.internal:1234/v1`, not `localhost`.
3. Click **Discover models**, then open the **Playground**.

No model? Add the built-in **deterministic provider**. It works offline and labels every response as simulated.

</details>

<details>
<summary><b>Guided tours</b>: agents, MCP and approvals, RAG, workflows, code, observability</summary>
<br />

- **Agents**
  1. Open **Agents → Install default agents**.
  2. Run the **Supervisor** with a question about one of your documents. Use a model with tool support.
  3. Follow the live timeline as it delegates to the Research agent.
- **MCP tools and approvals**
  1. Open **Integrations → Add server**, choose Streamable HTTP, and enter `http://mcp-demo-server:8000/mcp`.
  2. Review and enable the tools.
  3. Call `notify_customer`. The call creates an approval request.
  4. A member with the Security Reviewer role decides it in the **Approval center**.
- **RAG and evaluations**
  1. Open **Evaluations → Install the banking policies sample** (30 labeled questions).
  2. Run several strategies and compare the metrics. You can export the results as CSV or JSON.
  3. **Knowledge → RAG Playground** compares strategies on a single question.
- **Workflows** (enterprise profile)
  1. Open **Workflows → New workflow** and start from a template.
  2. **Publish** the workflow to Flowable, then **Run** it and follow each node's state.
- **Code intelligence**
  1. Open **Repositories → Connect repository → banking API sample**.
  2. Explore the files, the code graph, and the summary.
  3. To make code changes, install the SDLC agents and run **Agentic SDLC** on the repository.
- **Observability**
  1. Run `make up-observability`, then run an agent.
  2. Grafana is at <http://127.0.0.1:8313>, Jaeger at <http://127.0.0.1:8315> (search by execution ID), and Langfuse
     at <http://127.0.0.1:8312>. Passwords are in `.env`.

</details>

<details>
<summary><b>Service addresses and API docs</b></summary>
<br />

| Service | Address |
|---|---|
| Dashboard and API (edge) | <http://localhost:8300> |
| API docs: control plane · gateway · knowledge · agents · MCP hub | `/api/v1/docs` · `/api/v1/llm/docs` · `/api/v1/knowledge/docs` · `/api/v1/agents/docs` · `/api/v1/integrations/docs` |
| Control plane · gateway · knowledge · agents (direct) | `127.0.0.1:8301` · `8302` · `8303` · `8304` |
| MCP hub · demo MCP server · sandbox runner (direct) | `127.0.0.1:8306` · `8307` · `8308` |
| PostgreSQL · Redis · RabbitMQ · Qdrant · S3 | `127.0.0.1:55432` · `56379` · `56372` · `56333` · `56390` |

Every port can be changed in `.env`, and databases bind only to `127.0.0.1`.

To create a platform administrator (installation-level access, no tenant data):

```sh
docker compose exec control-plane nexus-control-plane create_platform_admin --email you@example.com
```

</details>

## Architecture

```mermaid
flowchart LR
    user["Browser · API clients"] --> edge["Edge<br/>NGINX"]
    edge --> dash["Dashboard<br/>React SPA"]
    edge --> cp["Control plane<br/>Django · identity, RBAC, audit, approvals, workflows"]
    edge --> gw["LLM gateway<br/>FastAPI + LiteLLM"]
    edge --> ke["Knowledge engine<br/>FastAPI"]
    edge --> ae["Agent engine<br/>FastAPI"]
    edge --> hub["MCP hub<br/>FastAPI + MCP SDK"]

    gw & ke & ae & hub -. "authorize · audit" .-> cp
    ae -- "jobs" --> aw["Agent worker<br/>Celery + LangGraph"]
    ke -- "jobs" --> kw["Knowledge worker<br/>Celery + ONNX"]
    aw --> gw & ke & hub
    aw --> sr["Sandbox runner"] --> sb[["Sandboxes<br/>no network, non-root"]]
    hub --> mcp["MCP servers"]
    gw --> llm["LM Studio · Ollama<br/>cloud providers · Bedrock"]
    cp -- "BPMN" --> fl["Flowable bridge"]
    cp -- "outbox" --> kafka[["Kafka"]]

    cp & gw & ke & ae & hub & aw --> pg[("PostgreSQL 18<br/>one database per service")]
    ke & kw --> qd[("Qdrant")]
    kw --> s3[("S3 storage")]
```

Each technology has one job.

| Concern | Technology |
|---|---|
| Control plane (identity, tenancy, RBAC, audit) | Django + DRF |
| AI execution APIs | FastAPI |
| Agent orchestration | LangGraph with PostgreSQL checkpoints |
| Model access | LiteLLM SDK |
| Tools | Model Context Protocol (MCP) |
| Business processes | Flowable (BPMN 2.0) |
| Domain events · background jobs | Kafka · RabbitMQ + Celery |
| Source of truth · cache | PostgreSQL 18 · Redis 8 |
| Vectors · lexical search · graph | Qdrant · Elasticsearch · Neo4j |
| AI observability | Langfuse (LangSmith optional) |

Services never decide who a caller is. They forward the caller's credential to the control plane, and they write audit
events through a transactional outbox. Agents act for their requester through short-lived delegation tokens, and the
hub re-authorizes every tool call.

The full design is in [ARCHITECTURE.md](ARCHITECTURE.md) and in [45 architecture decision records](docs/adr/README.md).

## Security model

- **Credentials**
  - Argon2id passwords.
  - Short-lived RS256 access tokens bound to revocable sessions.
  - Rotating `HttpOnly` refresh cookies with reuse detection.
  - Hashed, scope-limited API keys.
- **Isolation**
  - Every tenant query is filtered by organization and workspace.
  - Every vector hit is re-checked in PostgreSQL.
- **Secrets**
  - Provider and integration credentials are encrypted with AES-256-GCM and never returned.
  - URLs are checked against SSRF.
- **Agents**
  - Agents get only their requester's current permissions in one workspace.
  - Skills cannot grant tools.
  - Long-term memory is used only after a person approves it.
- **Audit**
  - The trail is append-only, enforced by an ORM guard and a PostgreSQL trigger.
  - Rows carry keyed integrity hashes.

More detail: [identity and access](docs/security/identity-and-access.md), [hardening
evaluation](docs/security/hardening-evaluation.md), and [security policy](SECURITY.md). NexusAI makes no regulatory
compliance claims.

## Project status

All 12 roadmap phases (0–11) are implemented. The [completion report](docs/completion-report.md) checks every
completion criterion with its evidence: **20 met, 3 partially met, and 0 not met.**

<details>
<summary><b>What is not verified yet</b></summary>
<br />

- **Real-model runs.** The full Agentic SDLC run and the model-based retrieval strategies have not run end to end with
  a real model. The development machine ran out of memory. Engine tests and live infrastructure checks cover both.
- **Cloud providers.** OpenAI, Anthropic, Gemini, and Bedrock are configured but not verified against live accounts.
  The AWS adapters are tested with botocore stubs ([docs/cloud/aws.md](docs/cloud/aws.md)).
- **Load testing.** It is deferred, so no numbers are published ([load-testing.md](docs/operations/load-testing.md)).
- **Kubernetes.** The chart covers the core services. Network policies need a CNI that enforces them, and egress is not
  restricted yet ([kubernetes.md](docs/operations/kubernetes.md)).
- **Not implemented:**
  - OIDC single sign-on;
  - PostgreSQL row-level security;
  - OCR for scanned PDFs;
  - email verification and password reset.
- **Sandboxes.** They are a single-tenant boundary. Public multi-tenant use needs gVisor, Kata, or a dedicated host
  ([ADR-0030](docs/adr/0030-sandbox-runner-and-isolation-boundary.md)).

The full list is in [ROADMAP.md](ROADMAP.md) and [TASKS.md](TASKS.md).

</details>

## Development

```sh
make install     # uv + pnpm from lockfiles
make dev-api     # Django on the host (8301) against the Compose databases
make dev-web     # Vite dev server (8305)
make check       # everything CI runs: lint, types, tests, build, OpenAPI drift
make help        # every target
```

| Suite | Command | What it covers |
|---|---|---|
| Backend | `make test-backend` | Pytest on real PostgreSQL 18 (Testcontainers): authorization, cross-tenant isolation, concurrency, crash and resume, approvals, SSRF. Coverage gate is 80% |
| Frontend | `make test-frontend` | Vitest and Testing Library |
| End-to-end | `make test-e2e` | Playwright against the running stack. The workflow spec needs `make up-enterprise` and `NEXUS_E2E_ENTERPRISE=1` |
| Security | `make security` | Bandit and Trivy |

<details>
<summary><b>Repository layout</b></summary>
<br />

| Path | Contents |
|---|---|
| `apps/control-plane` | Django control plane: accounts, tenancy, IAM, audit, approvals, workflows |
| `apps/dashboard` | React + TypeScript dashboard (Vite, Tailwind, shadcn/ui, TanStack Query) |
| `services/llm-gateway` | Providers, routing, resilience, budgets, usage |
| `services/knowledge-engine` | Ingestion, chunking, embeddings, retrieval strategies, evaluations, code intelligence |
| `services/agent-engine` | Agents, skills, LangGraph executions, tools, memory |
| `services/mcp-hub` · `services/mcp-demo-server` | MCP integration hub and a credential-free demo server |
| `services/sandbox-runner` | Isolated containers for code changes, tests, and scans |
| `services/workflow-bridge` · `services/workflow-worker` | Flowable (Spring Boot) and the Python node worker |
| `packages/` | Shared Python building blocks and the Testcontainers pytest plugin |
| `examples/` | Sample banking API and the RAG benchmark corpus |
| `deploy/helm/nexusai` | Helm chart |
| `docs/` | ADRs, architecture, API conventions, OpenAPI, operations, security, legal |

</details>

To regenerate the README media from the running stack:

```sh
NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots
NEXUS_CAPTURE_GIFS=1 NEXUS_GIF_LM_STUDIO_URL=http://host.docker.internal:1234/v1 \
  NEXUS_GIF_LM_STUDIO_MODEL=qwen/qwen3.6-35b-a3b \
  pnpm --dir apps/dashboard test:e2e readme-gifs && scripts/make-readme-gifs.sh
```

## Documentation

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Planes, deployment units, data ownership, consistency model |
| [REQUIREMENTS.md](REQUIREMENTS.md) · [ROADMAP.md](ROADMAP.md) | Numbered requirements; phases with acceptance criteria and verification |
| [docs/adr](docs/adr/README.md) | 45 architecture decision records |
| [docs/api/conventions.md](docs/api/conventions.md) | API conventions; OpenAPI schemas generated from code |
| [docs/operations/kubernetes.md](docs/operations/kubernetes.md) | Helm installation and limits |
| [docs/cloud/aws.md](docs/cloud/aws.md) | Optional AWS integration: setup, cost, cleanup, verification status |
| [docs/completion-report.md](docs/completion-report.md) | Completion criteria with evidence |
| [CHANGELOG.md](CHANGELOG.md) | Changes by phase |

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md), and report vulnerabilities as described in
[SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) for NexusAI's own code. Third-party dependencies keep their own licenses; see the [license
inventory](docs/legal/third-party.md).
