# Architecture Decision Records

ADRs record significant decisions, the alternatives considered, and their consequences. Each ADR contains
**Context, Decision, Alternatives, Consequences, Trade-offs,** and **Current implementation status**.
ADRs are immutable once accepted; a changed decision is recorded in a new ADR that supersedes the old one.

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-django-control-plane.md) | Django and DRF for the control plane | Accepted |
| [0002](0002-fastapi-ai-execution-plane.md) | FastAPI for the AI execution, knowledge, and integration services | Accepted |
| [0003](0003-langgraph-agent-orchestration.md) | LangGraph for agent orchestration | Accepted |
| [0004](0004-flowable-business-processes.md) | Flowable for business processes and its contract with LangGraph | Accepted |
| [0005](0005-litellm-model-abstraction.md) | LiteLLM inside a NexusAI-owned LLM gateway | Accepted |
| [0006](0006-kafka-and-rabbitmq-responsibilities.md) | Separate responsibilities for Kafka and RabbitMQ | Accepted |
| [0007](0007-postgresql-source-of-truth.md) | PostgreSQL as the transactional source of truth, one database per owning service | Accepted |
| [0008](0008-tenant-isolation.md) | Tenant isolation enforcement | Accepted |
| [0009](0009-authentication-tokens-and-sessions.md) | Authentication tokens, sessions, and revocation | Accepted |
| [0010](0010-scoped-rbac-model.md) | Scoped role-based access control | Accepted |
| [0011](0011-deployment-units-and-service-boundaries.md) | Deployment units and evolving service boundaries | Accepted |
| [0012](0012-optional-technologies-and-compose-profiles.md) | Optional technologies and Compose profiles | Accepted |
| [0013](0013-dependency-version-policy.md) | Dependency version policy | Accepted |
| [0014](0014-service-to-service-authorization-and-audit.md) | Service-to-service authorization and audit delivery | Accepted |
| [0015](0015-llm-gateway-routing-and-resilience.md) | LLM gateway routing, resilience, and labeling | Accepted |
| [0016](0016-provider-credential-encryption.md) | Encryption of provider credentials | Accepted |
| [0017](0017-budget-reservations.md) | Budget reservations with pessimistic locking | Accepted |
| [0018](0018-knowledge-ingestion-pipeline.md) | Knowledge engine and the ingestion pipeline | Accepted |
| [0019](0019-qdrant-vector-retrieval.md) | Qdrant for vector retrieval, with mandatory tenant filters | Accepted |
| [0020](0020-local-embeddings.md) | Local embeddings with sentence-transformers models on ONNX Runtime | Accepted |
| [0021](0021-grounded-answers-and-citations.md) | Grounded answers, citations, and insufficient evidence | Accepted |
| [0022](0022-agent-engine-ownership-and-delegated-authorization.md) | Agent engine data ownership and delegated authorization | Accepted |
| [0023](0023-agent-execution-engine.md) | Agent execution engine: graph, checkpoints, tools, and recovery | Accepted |
| [0024](0024-skills-framework.md) | Skills as versioned instruction packages that cannot grant permissions | Accepted |
| [0025](0025-agent-memory.md) | Agent memory: short-term state and approved long-term memory | Accepted |
| [0026](0026-mcp-integration-hub.md) | MCP integration hub | Accepted |
| [0027](0027-tool-risk-categories-and-policy.md) | Tool risk categories and the policy check | Accepted |
| [0028](0028-approval-center.md) | Approval center bound to exact actions | Accepted |
| [0029](0029-service-accounts-and-invitations.md) | Service accounts and invitation links | Accepted |
| [0030](0030-sandbox-runner-and-isolation-boundary.md) | Sandbox runner and its isolation boundary | Accepted |
| [0031](0031-code-intelligence.md) | Code intelligence in the knowledge engine | Accepted |
| [0032](0032-agentic-sdlc.md) | Agentic SDLC workflow | Accepted |
| [0033](0033-retrieval-strategies-and-chunking.md) | Retrieval strategies and advanced chunking | Accepted |
| [0034](0034-lexical-and-graph-indexes.md) | Lexical and graph indexes (Elasticsearch and Neo4j) | Accepted |
| [0035](0035-rag-evaluation.md) | RAG evaluation | Accepted |
| [0036](0036-workflows-on-flowable.md) | Visual workflows compiled to BPMN and run on Flowable | Accepted |
| [0037](0037-kafka-domain-events-and-dead-letters.md) | Kafka domain events, idempotent consumers, and dead letters | Accepted |
| [0038](0038-saga-compensation.md) | Saga compensation for workflow runs | Accepted |
| [0039](0039-feature-flags.md) | Feature flags | Accepted |
| [0040](0040-telemetry-pipeline.md) | Telemetry pipeline: OpenTelemetry, Prometheus, redaction | Accepted |
| [0041](0041-ai-observability-langfuse.md) | AI observability with self-hosted Langfuse (LangSmith optional) | Accepted |
| [0042](0042-sli-slo-and-dashboards.md) | SLIs, SLO targets, and Grafana dashboards | Accepted |
| [0043](0043-aws-integration.md) | Optional AWS integration (Bedrock, Bedrock Agents, AgentCore) | Accepted |
| [0044](0044-kubernetes-deployment.md) | Kubernetes deployment with one Helm chart | Accepted |
| [0045](0045-dashboard-shell-design-system-and-localization.md) | Dashboard shell, design system, and localization | Accepted |

## Coverage of the brief's required ADR topics (brief §32)

| # | Topic | ADR |
|---|---|---|
| 1 | Why Django for the control plane | 0001 |
| 2 | Why FastAPI for AI execution | 0002 |
| 3 | Why LangGraph for agent orchestration | 0003 |
| 4 | Why Flowable for business processes | 0004 |
| 5 | Why LiteLLM for model abstraction | 0005, 0015 |
| 6 | Why Kafka and RabbitMQ have different responsibilities | 0006 |
| 7 | Why PostgreSQL is the source of truth | 0007 |
| 8 | Why Qdrant for vector retrieval | 0019 |
| 9 | Why Elasticsearch for lexical retrieval | Planned (P7) |
| 10 | Why Neo4j for relationship exploration | Planned (P6) |
| 11 | Why Langfuse is the default observability platform | Planned (P9) |
| 12 | Why LangSmith is optional | Planned (P9) |
| 13 | How local runtime and AgentCore differ | Planned (P10) |
| 14 | How MCP differs from direct tool calling | Planned (P5) |
| 15 | How tenant isolation is enforced | 0008 (+ 0010, 0014, 0019) |
| 16 | How agent execution is sandboxed | Planned (P6) |
| 17 | How human approval is bound to specific actions | Planned (P5) |
| 18 | How idempotency protects side effects | Planned (P4) |
| 19 | How the transactional outbox provides reliable publication | 0014 (audit events, P2); domain events planned (P8) |
| 20 | Where strong and eventual consistency are used | Planned (P8); summary in ARCHITECTURE.md §10 |
| 21 | How the application handles network partitions | Planned (P8); summary in ARCHITECTURE.md §10 |
| 22 | How service boundaries evolve with usage | 0011 |
| 23 | Why certain technologies are optional | 0012 |

## Template

```markdown
# ADR-NNNN: Title

- Status: Proposed | Accepted | Superseded by ADR-XXXX
- Date: YYYY-MM-DD

## Context
## Decision
## Alternatives
## Consequences
## Trade-offs
## Current implementation status
```
