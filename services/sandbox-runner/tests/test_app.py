"""Health endpoints, the OpenAPI export, documentation URLs, and the background tasks of the application."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from nexus_sandbox.cli import main as cli_main
from nexus_sandbox.config import Settings
from nexus_sandbox.helper import HELPER
from nexus_sandbox.main import create_app
from tests.conftest import Env, make_settings

pytestmark = pytest.mark.anyio


def test_the_in_sandbox_helper_is_valid_python() -> None:
    compile(HELPER, "<sandbox-helper>", "exec")


async def test_health_endpoints(env: Env) -> None:
    live = await env.client.get("/health/live")
    assert live.json()["status"] == "ok"
    ready = await env.client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ok", "checks": {"database": "ok", "docker": "ok"}}
    docs = await env.client.get("/api/v1/sandboxes/docs")
    assert docs.status_code == 200
    schema = (await env.client.get("/api/v1/sandboxes/openapi.json")).json()
    assert "/api/v1/sandboxes/{sandbox_id}/runs" in schema["paths"]


@pytest.mark.usefixtures("_migrated")
async def test_readiness_reports_an_unreachable_docker_engine() -> None:
    settings = make_settings(docker_host="tcp://127.0.0.1:1", docker_timeout_seconds=5)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://sandbox.test") as client:
            ready = await client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["checks"]["database"] == "ok"
    assert ready.json()["checks"]["docker"].startswith("error")


async def test_readiness_reports_an_unreachable_database() -> None:
    settings = make_settings(
        docker_host="tcp://127.0.0.1:1",
        database_url="postgresql://nobody:x@127.0.0.1:1/none",
        docker_timeout_seconds=5,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://sandbox.test") as client:
            ready = await client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["checks"]["database"].startswith("error")


@pytest.mark.usefixtures("_migrated")
async def test_background_tasks_start_and_stop() -> None:
    settings = make_settings(
        docker_host="tcp://127.0.0.1:1",
        background_tasks_enabled=True,
        service_token="t" * 40,  # type: ignore[arg-type]
        control_plane_url="http://127.0.0.1:1",
        docker_timeout_seconds=5,
        reaper_interval_seconds=5,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        rt: Any = app.state.sandbox
        assert rt.settings.background_tasks_enabled


def test_cli_exports_openapi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = tmp_path / "openapi.json"
    cli_main(["openapi", "--output", str(output)])
    document = json.loads(output.read_text())
    assert document["info"]["title"] == "NexusAI Sandbox Runner API"
    paths = document["paths"]
    assert set(paths) == {
        "/api/v1/sandboxes",
        "/api/v1/sandboxes/{sandbox_id}",
        "/api/v1/sandboxes/{sandbox_id}/tree",
        "/api/v1/sandboxes/{sandbox_id}/files",
        "/api/v1/sandboxes/{sandbox_id}/patch",
        "/api/v1/sandboxes/{sandbox_id}/diff",
        "/api/v1/sandboxes/{sandbox_id}/runs",
    }
    assert set(paths["/api/v1/sandboxes/{sandbox_id}/files"]) == {"get", "put"}
    assert set(paths["/api/v1/sandboxes/{sandbox_id}"]) == {"get", "delete"}


def test_default_settings_point_at_the_socket_proxy() -> None:
    settings = Settings(environment="test")
    assert settings.docker_host == "tcp://docker-proxy:2375"
    assert settings.knowledge_url == "http://knowledge-engine:8000"
    assert settings.sandbox_image == "nexus/sandbox-python:local"
    assert (settings.command_timeout_seconds, settings.max_command_timeout_seconds) == (300, 900)
    assert settings.default_ttl_seconds == 1800
