# syntax=docker/dockerfile:1.7
# NexusAI knowledge engine image (API, Celery worker, migrations). Build context: repository root.
# The worker clones Git repositories for code intelligence (ADR-0031), so the runtime image includes git; the
# bundled sample repositories (examples/) are copied read-only to /opt/nexus/examples.

ARG PYTHON_IMAGE=python:3.13.18-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src

# Dependency layer: lockfile and every workspace member's metadata (uv resolves the whole workspace).
COPY pyproject.toml uv.lock ./
COPY apps/control-plane/pyproject.toml apps/control-plane/pyproject.toml
COPY services/llm-gateway/pyproject.toml services/llm-gateway/pyproject.toml
COPY services/knowledge-engine/pyproject.toml services/knowledge-engine/pyproject.toml
COPY services/agent-engine/pyproject.toml services/agent-engine/pyproject.toml
COPY services/mcp-demo-server/pyproject.toml services/mcp-demo-server/pyproject.toml
COPY services/mcp-hub/pyproject.toml services/mcp-hub/pyproject.toml
COPY services/sandbox-runner/pyproject.toml services/sandbox-runner/pyproject.toml
COPY services/workflow-worker/pyproject.toml services/workflow-worker/pyproject.toml
COPY packages/nexus-common/pyproject.toml packages/nexus-common/pyproject.toml
COPY packages/nexus-service/pyproject.toml packages/nexus-service/pyproject.toml
COPY packages/nexus-testing/pyproject.toml packages/nexus-testing/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package nexus-knowledge-engine

COPY packages/nexus-common/src packages/nexus-common/src
COPY packages/nexus-service/src packages/nexus-service/src
COPY services/knowledge-engine/src services/knowledge-engine/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package nexus-knowledge-engine

# The embedding and reranking models are part of the image, so the service never downloads anything at
# runtime.
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RUN NEXUS_KNOWLEDGE_ENVIRONMENT=test \
    NEXUS_KNOWLEDGE_EMBEDDING_MODEL=${EMBEDDING_MODEL} \
    NEXUS_KNOWLEDGE_EMBEDDING_CACHE_DIR=/opt/models \
    HF_HOME=/tmp/huggingface \
    /opt/venv/bin/nexus-knowledge download-model \
    && rm -rf /tmp/huggingface

FROM ${PYTHON_IMAGE} AS runtime
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
LABEL org.opencontainers.image.title="nexus-knowledge-engine" \
      org.opencontainers.image.description="NexusAI knowledge engine: ingestion, embeddings, retrieval, cited answers, code intelligence" \
      org.opencontainers.image.licenses="MIT"

# Apply Debian security updates published after the base image was built, install git (repository sources),
# and remove pip (unused at runtime).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/python3.13/site-packages/pip* /usr/local/bin/pip* \
    && groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid nexus --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin nexus

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/models /opt/models
# Sample repositories ({"type": "sample", "name": "banking-api"}): owned by root, read-only for the service user.
COPY examples /opt/nexus/examples
RUN chmod -R u=rwX,go=rX /opt/nexus/examples

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NEXUS_KNOWLEDGE_EMBEDDING_MODEL=${EMBEDDING_MODEL} \
    NEXUS_KNOWLEDGE_EMBEDDING_CACHE_DIR=/opt/models \
    NEXUS_KNOWLEDGE_CODE_EXAMPLES_DIR=/opt/nexus/examples \
    HF_HOME=/tmp/huggingface \
    HF_HUB_OFFLINE=1

USER 10001:10001
WORKDIR /tmp
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"]

# The API listens on all interfaces of the container's own network namespace so the edge can reach it;
# Compose publishes the port on 127.0.0.1 only. The worker and migration job override the command.
CMD ["nexus-knowledge", "serve", "--host", "0.0.0.0"]
