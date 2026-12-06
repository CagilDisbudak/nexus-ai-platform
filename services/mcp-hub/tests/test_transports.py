"""Real transports: the demonstration server launched over stdio and served over Streamable HTTP."""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from nexus_hub import connector as mcp
from nexus_hub.config import Settings
from nexus_hub.connector import Endpoint, McpConnector
from nexus_hub.policy import action_hash, needs_approval, permission_for, suggest_risk
from nexus_hub.secrets_box import SecretBox, SecretBoxError
from nexus_mcp_demo.cli import http_app
from nexus_mcp_demo.store import Store
from nexus_service.errors import ProblemError

pytestmark = pytest.mark.anyio


async def test_stdio_server_from_the_operator_allowlist(tmp_path: Path) -> None:
    database = str(tmp_path / "desk.sqlite")
    settings = Settings(
        environment="test",
        stdio_servers=json.dumps(  # type: ignore[arg-type]
            {
                "demo": {
                    "command": "nexus-mcp-demo",
                    "args": ["--transport", "stdio", "--database", database],
                }
            }
        ),
    )
    connector = McpConnector(settings)
    workspace_a, workspace_b = uuid.uuid4(), uuid.uuid4()

    def endpoint(workspace: uuid.UUID) -> Endpoint:
        return Endpoint(
            transport="stdio", workspace_id=workspace, timeout_seconds=30, stdio_server="demo"
        )

    async with connector.connect(endpoint(workspace_a)) as client:
        found = await mcp.discover(client)
        sent = await mcp.call(
            client,
            "notify_customer",
            {"ticket_id": "SD-1001", "message": "Done."},
            max_output_bytes=16_384,
        )
    assert len(found.tools) == 10
    assert found.resources_count == 1
    assert sent.is_error is False
    assert sent.structured["sent"] is True
    # A new process (the next call) sees the state of its own workspace only.
    async with connector.connect(endpoint(workspace_a)) as client:
        mine = await mcp.call(client, "list_notifications", {}, max_output_bytes=16_384)
    async with connector.connect(endpoint(workspace_b)) as client:
        theirs = await mcp.call(client, "list_notifications", {}, max_output_bytes=16_384)
    assert len(mine.structured["notifications"]) == 1
    assert theirs.structured["notifications"] == []
    with pytest.raises(ProblemError) as caught:
        async with connector.connect(Endpoint("stdio", workspace_a, 5, stdio_server="bash")):
            pass
    assert caught.value.code == "stdio_server_unavailable"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def http_server() -> Iterator[tuple[str, list[dict[str, str]]]]:
    seen: list[dict[str, str]] = []
    app = http_app(Store(), ["127.0.0.1:*"])

    async def recording(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            seen.append({k.decode(): v.decode() for k, v in scope["headers"]})
        await app(scope, receive, send)

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(recording, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp", seen
    server.should_exit = True
    thread.join(timeout=10)


async def test_streamable_http_with_credentials_and_ssrf_guard(
    http_server: tuple[str, list[dict[str, str]]],
) -> None:
    url, seen = http_server
    workspace = uuid.uuid4()
    endpoint = Endpoint(
        transport="streamable_http",
        workspace_id=workspace,
        timeout_seconds=15,
        url=url,
        headers={"Authorization": "Bearer demo-token"},
    )
    with pytest.raises(ProblemError) as caught:
        async with McpConnector(Settings(environment="test")).connect(endpoint):
            pass
    assert (
        caught.value.code == "server_url_not_allowed"
    )  # loopback is refused unless explicitly allowed

    connector = McpConnector(Settings(environment="test", allow_loopback=True))
    async with connector.connect(endpoint) as client:
        found = await mcp.discover(client)
        result = await mcp.call(
            client, "search_tickets", {"query": "supplier"}, max_output_bytes=16_384
        )
    assert found.server_info["name"] == "nexusai-service-desk"
    assert [t["id"] for t in result.structured["tickets"]] == ["SD-1002"]
    assert seen
    assert all(h.get("authorization") == "Bearer demo-token" for h in seen)
    assert all(h.get("x-nexusai-workspace-id") == str(workspace) for h in seen)


def test_policy_units() -> None:
    assert suggest_risk({"readOnlyHint": True, "destructiveHint": True}) == "destructive"
    assert suggest_risk({"openWorldHint": True}) == "external_write"
    assert suggest_risk({}) == "internal_write"
    assert permission_for("read_only") == "tool:execute_read"
    assert permission_for("privileged") == "tool:execute_write"
    with pytest.raises(ValueError, match="Unknown risk"):
        permission_for("harmless")
    assert needs_approval("internal_write", False) is False
    assert needs_approval("internal_write", True) is True
    assert needs_approval("read_only", True) is False
    assert all(needs_approval(r, False) for r in ("external_write", "privileged", "destructive"))
    a = {
        "organization_id": "o",
        "workspace_id": "w",
        "server": "s",
        "tool": "t",
        "arguments": {"b": 1, "a": "ü"},
    }
    b = {
        "tool": "t",
        "server": "s",
        "arguments": {"a": "ü", "b": 1},
        "workspace_id": "w",
        "organization_id": "o",
    }
    assert action_hash(a) == action_hash(b)
    assert action_hash(a) != action_hash({**a, "arguments": {"a": "ü", "b": 2}})


def test_settings_and_secret_box() -> None:
    from nexus_hub.config import ConfigurationError

    with pytest.raises(ConfigurationError):
        Settings(environment="production", _env_file=None, allow_loopback=True)  # type: ignore[call-arg]
    with pytest.raises(ConfigurationError, match="stdio server key"):
        Settings(environment="test", stdio_servers='{"Bad Key": {"command": "x"}}')  # type: ignore[arg-type]
    box = SecretBox(b"k" * 32)
    server = uuid.uuid4()
    sealed = box.encrypt("secret", server_id=server)
    assert box.decrypt(sealed, server_id=server) == "secret"
    with pytest.raises(SecretBoxError):
        box.decrypt(sealed, server_id=uuid.uuid4())
