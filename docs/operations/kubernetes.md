# Kubernetes deployment (Helm)

Chart: `deploy/helm/nexusai` (ADR-0044). It deploys:

- the core services: control plane, LLM gateway, knowledge engine and worker, agent engine and worker, MCP hub and
  demo server, dashboard, and edge;
- optionally, bundled single-replica infrastructure for evaluation: PostgreSQL with the provisioning job, Redis,
  RabbitMQ, Qdrant, and SeaweedFS.

## What the chart sets

**Workloads**
- Every Deployment has its own ServiceAccount, with token automount off.
- Pods run as non-root with seccomp `RuntimeDefault`.
- Containers have a read-only root filesystem, drop all capabilities, and disallow privilege escalation; the only
  writable path is a memory-backed `/tmp`.

**Health and rollout**
- Startup, liveness, and readiness probes call the services' health endpoints with `Host: localhost`, so Django's
  allowed-hosts check passes.
- Rollouts are rolling with `maxUnavailable: 0`.
- A `preStop` delay lets endpoints drain before shutdown.
- Database migrations run as an init container.

**Scaling**
- HorizontalPodAutoscalers on CPU for the API services and the edge, with PodDisruptionBudgets.

**Network policies**
- Ingress is denied by default.
- Anyone may reach the edge.
- The edge and the applications may reach the applications.
- The applications may reach the infrastructure.

**Configuration**
- Secrets come from one Secret created from `.env`; environment values reference its keys as `$(NAME)`.
- The control plane's RS256 signing key comes from the Secret `nexusai-jwt`.
- The edge's NGINX configuration is rendered for cluster DNS.

## Install on a local cluster (verified 2026-12-07 with kind 1.37, arm64)

```sh
kind create cluster --name nexusai
for image in control-plane llm-gateway knowledge-engine agent-engine mcp-hub mcp-demo-server dashboard edge; do
  kind load docker-image "nexus/${image}:local" --name nexusai
done
kubectl create namespace nexusai
kubectl -n nexusai create secret generic nexusai-secrets --from-env-file=.env
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out private.pem
kubectl -n nexusai create secret generic nexusai-jwt --from-file=private.pem && rm private.pem
helm upgrade --install nexusai deploy/helm/nexusai -n nexusai --wait --timeout 10m
kubectl -n nexusai port-forward svc/edge 8300:80
```

**Result**
- `helm lint` passes, and the chart renders 57 resources.
- All 16 pods became ready.
- Through the edge, `/edge/health` returned 200 and a registration returned 201.

**Findings fixed during the install**
- Probes needed the `Host` header.
- Production mode requires a mounted JWT key.
- The demo server's health path is `/health`.

## Not covered by the chart and limitations

- **Sandbox runner:** needs a Docker Engine. On Kubernetes, use a dedicated sandbox host or gVisor/Kata (ADR-0030).
- **Enterprise and observability profiles:** Flowable, Kafka, Elasticsearch, Neo4j, Langfuse, and Prometheus are left
  to their official charts or operators.
- **Network policies:** **not enforced by kind's default CNI** (kindnet). They were rendered and created but not
  exercised. A policy-enforcing CNI (Calico, Cilium) is required.
- **Egress:** not restricted.
- **Bundled infrastructure:** for evaluation only. Production uses managed PostgreSQL, Redis, RabbitMQ, Qdrant, and
  S3.
- **Blue-green:** run a second release with a different name and switch the edge Service or Ingress selector to it.
  Rolling updates are the default.
