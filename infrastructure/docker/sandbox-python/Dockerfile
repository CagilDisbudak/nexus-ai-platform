# syntax=docker/dockerfile:1.7
# NexusAI sandbox image (ADR-0030, SDLC-003): the only image the sandbox runner starts for agent code changes.
#
# Sandboxes run with network_mode=none, so everything a repository needs must already be in this image; nothing is
# installed at run time. The image never runs a service: the runner starts `sleep <ttl>` and executes allowlisted
# commands (pytest, Bandit, git) inside it. Build context: this directory (no files are copied) or the repository
# root, for example:
#   docker build -t nexus/sandbox-python:local -f infrastructure/docker/sandbox-python/Dockerfile .

ARG PYTHON_IMAGE=python:3.13.18-slim-trixie

FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="nexus-sandbox-python" \
      org.opencontainers.image.description="NexusAI sandbox: Python 3.13, git, pytest, Bandit, and the sample repository's pinned dependencies" \
      org.opencontainers.image.licenses="MIT"

# Debian security updates published after the base image was built, git for snapshots and diffs, and the
# unprivileged sandbox user (uid/gid 10001, home on the /tmp tmpfs).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 sandbox \
    && useradd --uid 10001 --gid sandbox --no-create-home --home-dir /tmp --shell /usr/sbin/nologin sandbox

# Exactly the pins of examples/banking-api/requirements.txt (keep both lists identical). pip is removed afterwards,
# so code running in a sandbox cannot install packages (it has no network either).
RUN pip install --no-cache-dir --disable-pip-version-check --no-compile \
        Django==5.2.20 \
        djangorestframework==3.18.3 \
        pytest==9.2.0 \
        pytest-django==4.14.0 \
        bandit==1.9.4 \
    && rm -rf /usr/local/lib/python3.13/site-packages/pip* /usr/local/bin/pip*

ENV HOME=/tmp \
    LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GIT_CONFIG_NOSYSTEM=1 \
    GIT_AUTHOR_NAME="NexusAI Sandbox" \
    GIT_AUTHOR_EMAIL=sandbox@nexusai.invalid \
    GIT_COMMITTER_NAME="NexusAI Sandbox" \
    GIT_COMMITTER_EMAIL=sandbox@nexusai.invalid

USER 10001:10001
# Replaced at run time by a 256 MiB tmpfs owned by the sandbox user (the root filesystem is read-only).
WORKDIR /workspace
