"""Pytest plugin that provides real infrastructure to NexusAI integration tests.

Behavior is configured per project through ini options:

``nexus_env``
    ``KEY=VALUE`` lines applied with ``os.environ.setdefault`` before any other plugin (including
    pytest-django) imports application settings.

``nexus_postgres``
    ``auto`` starts a disposable PostgreSQL container with Testcontainers unless the variable named by
    ``nexus_postgres_url_env`` is already set (for example by CI service containers). ``off`` disables it.

The environment is prepared in a hook *wrapper*, which runs before every regular
``pytest_load_initial_conftests`` implementation regardless of plugin registration order. This matters
because pytest-django configures Django in that hook, and Django settings read the database URL at import.
"""

from __future__ import annotations

import atexit
import os
import secrets
import shutil
import subprocess  # nosec B404 - fixed-argument docker CLI call, see _ensure_docker_host
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

DEFAULT_POSTGRES_IMAGE = "postgres:18.7-alpine"
_DEFAULT_DOCKER_SOCKET = Path("/var/run/docker.sock")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(
        "nexus_env",
        type="linelist",  # type: ignore[maybe-unrecognized-str-typeform]  # mypy 1.19 false positive
        default=[],
        help="KEY=VALUE environment defaults applied before application settings are imported.",
    )
    parser.addini(
        "nexus_postgres",
        default="off",
        help="'auto' to start a PostgreSQL Testcontainer when no database URL is provided; 'off' to disable.",
    )
    parser.addini(
        "nexus_postgres_url_env",
        default="NEXUS_DATABASE_URL",
        help="Environment variable that carries the PostgreSQL connection URL.",
    )
    parser.addini(
        "nexus_postgres_image",
        default=DEFAULT_POSTGRES_IMAGE,
        help="PostgreSQL image used for the Testcontainer.",
    )


@pytest.hookimpl(wrapper=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> Generator[None, Any, Any]:
    _apply_env_defaults(early_config.getini("nexus_env"))
    if str(early_config.getini("nexus_postgres")).strip().lower() == "auto":
        url_env = str(early_config.getini("nexus_postgres_url_env"))
        if not os.environ.get(url_env):
            os.environ[url_env] = _start_postgres(str(early_config.getini("nexus_postgres_image")))
    return (yield)


def _apply_env_defaults(lines: list[str]) -> None:
    for line in lines:
        key, separator, value = line.partition("=")
        if not separator or not key.strip():
            raise pytest.UsageError(f"Invalid nexus_env entry {line!r}; expected KEY=VALUE.")
        os.environ.setdefault(key.strip(), value.strip())


def _ensure_docker_host() -> None:
    """Point Testcontainers at Docker Desktop's per-user socket when the default socket is absent."""
    if os.environ.get("DOCKER_HOST") or _DEFAULT_DOCKER_SOCKET.exists():
        return
    docker = shutil.which("docker")
    if docker is None:
        return
    # Fixed argument list without a shell; the executable path comes from PATH resolution.
    result = subprocess.run(  # noqa: S603  # nosec B603
        [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    host = result.stdout.strip()
    if result.returncode == 0 and host:
        os.environ["DOCKER_HOST"] = host
        # Ryuk (the Testcontainers reaper) mounts the socket path as seen inside the Docker VM.
        os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE", str(_DEFAULT_DOCKER_SOCKET))


def _start_postgres(image: str) -> str:
    _ensure_docker_host()
    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise pytest.UsageError(
            "testcontainers[postgres] is required for nexus_postgres=auto"
        ) from exc

    password = secrets.token_urlsafe(24)
    container = PostgresContainer(
        image=image,
        username="nexus",
        password=password,
        dbname="nexus",
        driver=None,
    ).with_command("postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off")
    try:
        container.start()
    except Exception as exc:
        raise pytest.UsageError(
            "Could not start a PostgreSQL Testcontainer. Start Docker, or set NEXUS_DATABASE_URL to an "
            f"existing PostgreSQL server. Cause: {exc}"
        ) from exc
    atexit.register(container.stop)
    host = container.get_container_host_ip()
    port = container.get_exposed_port(5432)
    return f"postgresql://nexus:{password}@{host}:{port}/nexus"
