# syntax=docker/dockerfile:1.7
# NexusAI control plane image. Build context: repository root.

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

# Dependency layer: only lockfile and project metadata, so source edits do not invalidate it.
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
    uv sync --frozen --no-dev --no-install-workspace --package nexus-control-plane

COPY packages/nexus-common/src packages/nexus-common/src
COPY apps/control-plane/src apps/control-plane/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package nexus-control-plane

# Collect static assets (API documentation UI). The secret is a build-time placeholder only:
# collectstatic does not sign or persist anything with it, and it never reaches the runtime image.
RUN NEXUS_ENVIRONMENT=test NEXUS_SECRET_KEY=collectstatic-build-placeholder \
    NEXUS_STATIC_ROOT=/opt/static \
    /opt/venv/bin/nexus-control-plane collectstatic --noinput --verbosity 0

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="nexus-control-plane" \
      org.opencontainers.image.description="NexusAI control plane: identity, tenancy, access control, audit" \
      org.opencontainers.image.licenses="MIT"

# Apply Debian security updates published after the base image was built, and remove pip: the runtime never
# installs packages, and pip vendors libraries (urllib3, msgpack) that vulnerability scanners flag.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/python3.13/site-packages/pip* /usr/local/bin/pip* \
    && groupadd --system --gid 10001 nexus \
    && useradd --system --uid 10001 --gid nexus --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin nexus \
    && mkdir -p /var/lib/nexus/keys \
    && chown -R nexus:nexus /var/lib/nexus

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/static /opt/static
COPY apps/control-plane/gunicorn.conf.py /etc/nexus/gunicorn.conf.py

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=nexus_control.settings \
    NEXUS_STATIC_ROOT=/opt/static

USER 10001:10001
WORKDIR /tmp
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"]

CMD ["gunicorn", "--config", "/etc/nexus/gunicorn.conf.py", "nexus_control.wsgi:application"]
