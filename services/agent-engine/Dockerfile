# syntax=docker/dockerfile:1.7
# NexusAI agent engine image (API, Celery execution worker, migrations). Build context: repository root.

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
    uv sync --frozen --no-dev --no-install-workspace --package nexus-agent-engine

COPY packages/nexus-common/src packages/nexus-common/src
COPY packages/nexus-service/src packages/nexus-service/src
COPY services/agent-engine/src services/agent-engine/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package nexus-agent-engine

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="nexus-agent-engine" \
      org.opencontainers.image.description="NexusAI agent engine: versioned agents, skills, LangGraph executions, memory" \
      org.opencontainers.image.licenses="MIT"

# Apply Debian security updates published after the base image was built, and remove pip (unused at runtime).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/python3.13/site-packages/pip* /usr/local/bin/pip* \
    && groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid nexus --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin nexus

COPY --from=builder /opt/venv /opt/venv
# Bundled example skills offered by the skill catalog (read-only; installing copies them into the database).
COPY skills /opt/nexus/skills

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NEXUS_AGENTS_SKILLS_CATALOG_DIR=/opt/nexus/skills

USER 10001:10001
WORKDIR /tmp
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"]

# The API listens on all interfaces of the container's own network namespace so the edge can reach it;
# Compose publishes the port on 127.0.0.1 only. The worker and migration job override the command.
CMD ["nexus-agents", "serve", "--host", "0.0.0.0"]
