# ADR-0044: Kubernetes deployment with one Helm chart

- Status: Accepted
- Date: 2026-12-08

## Context

Phase 11 requires Kubernetes manifests, Helm charts, network policies, autoscaling, and deployment strategies
(ROADMAP Phase 11). Docker Compose stays the development environment. The enterprise and observability components
(Flowable, Kafka, Elasticsearch, Neo4j, Langfuse, Prometheus, Grafana) already have maintained official charts or
operators.

## Decision

**One chart for the NexusAI services.** `deploy/helm/nexusai` deploys the control plane, LLM gateway, knowledge engine
and worker, agent engine and worker, MCP hub and demo server, dashboard, and edge. Each service is one entry in
`values.yaml`, rendered by a shared template.

**Bundled infrastructure for evaluation only.** A flag adds single-replica PostgreSQL (with the provisioning job),
Redis, RabbitMQ, Qdrant, and SeaweedFS. Production points the services at managed equivalents.

**Workloads are hardened by default.**
- Each Deployment has its own ServiceAccount, with token automount off.
- Pods run as non-root with seccomp `RuntimeDefault`.
- Containers have a read-only root filesystem and drop all capabilities.
- Startup, liveness, and readiness probes are set for every service.

**Rollouts.** Rolling updates use `maxUnavailable: 0` and a `preStop` drain. Migrations run in an init container.
Blue-green is a second release behind a switched Service or Ingress selector.

**Scaling.** HorizontalPodAutoscalers on CPU and PodDisruptionBudgets cover the API services and the edge.

**Network policies.** Ingress is denied by default, with explicit edge → applications → infrastructure paths.

**Secrets.** Secrets come from a Secret created out of band (from `.env`) and from `nexusai-jwt` for the RS256 key.
The chart never contains secret values.

**Not in the chart:**
- The enterprise and observability profiles use their official charts.
- The sandbox runner needs a Docker Engine or a gVisor/Kata runtime (ADR-0030).

## Consequences

- `helm lint` passes, and the chart installed on kind 1.37 with all 16 pods ready
  ([docs/operations/kubernetes.md](../operations/kubernetes.md)).
- Network policies need a CNI that enforces them (Calico, Cilium). They were not exercised on kind's default CNI.
- Egress is not restricted yet.
