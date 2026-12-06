"""The demonstration server over the real MCP protocol (in process and over Streamable HTTP)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from mcp import Client

from nexus_mcp_demo.cli import http_app
from nexus_mcp_demo.server import build_server
from nexus_mcp_demo.store import Store

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def payload(result: Any) -> dict[str, Any]:
    assert not result.is_error, result
    return dict(result.structured_content)


async def test_discovery_and_annotations() -> None:
    async with Client(build_server(Store())) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        resources = (await client.list_resources()).resources
        prompts = (await client.list_prompts()).prompts
    assert set(tools) == {
        "search_tickets",
        "get_ticket",
        "list_notifications",
        "add_comment",
        "update_status",
        "notify_customer",
        "delete_ticket",
        "create_pull_request",
        "list_pull_requests",
        "get_pull_request",
    }
    assert tools["search_tickets"].annotations.read_only_hint is True
    assert tools["notify_customer"].annotations.open_world_hint is True
    assert tools["delete_ticket"].annotations.destructive_hint is True
    assert tools["get_ticket"].input_schema["properties"]["ticket_id"]["pattern"] == r"^SD-\d{4}$"
    assert [str(r.uri) for r in resources] == ["servicedesk://runbook"]
    assert [p.name for p in prompts] == ["triage_ticket"]


async def test_tools_change_partitioned_state(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store()
    async with Client(build_server(store)) as client:
        found = payload(await client.call_tool("search_tickets", {"query": "refund"}))
        assert [t["id"] for t in found["tickets"]] == ["SD-1001"]
        payload(
            await client.call_tool(
                "add_comment", {"ticket_id": "SD-1001", "comment": "Checked the warehouse log."}
            )
        )
        updated = payload(
            await client.call_tool(
                "update_status", {"ticket_id": "SD-1001", "status": "in_progress"}
            )
        )
        assert updated["ticket"]["status"] == "in_progress"
        sent = payload(
            await client.call_tool(
                "notify_customer", {"ticket_id": "SD-1001", "message": "We are on it."}
            )
        )
        assert sent["notification"]["customer"] == "Northwind Traders"
        detail = payload(await client.call_tool("get_ticket", {"ticket_id": "SD-1001"}))
        assert detail["comments"][0]["body"] == "Checked the warehouse log."
        assert len(payload(await client.call_tool("list_notifications", {}))["notifications"]) == 1
        payload(await client.call_tool("delete_ticket", {"ticket_id": "SD-1004"}))
        missing = await client.call_tool("get_ticket", {"ticket_id": "SD-1004"})
        assert missing.is_error
        invalid = await client.call_tool("get_ticket", {"ticket_id": "1001"})
        assert invalid.is_error

    # Another workspace sees fresh seed data, not the changes above.
    monkeypatch.setenv("NEXUS_MCP_DEMO_PARTITION", "other-workspace")
    async with Client(build_server(store)) as client:
        assert payload(await client.call_tool("list_notifications", {}))["notifications"] == []
        assert payload(await client.call_tool("search_tickets", {"limit": 50}))["count"] == 4


async def test_streamable_http_with_workspace_header() -> None:
    app = http_app(Store(), ["testserver"])

    async def rpc(
        client: httpx.AsyncClient, method: str, params: dict[str, Any], headers: dict[str, str]
    ) -> Any:
        response = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            headers={"Accept": "application/json, text/event-stream", **headers},
        )
        assert response.status_code == 200, response.text
        return response.json()

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            assert (await client.get("/health")).json() == {"status": "up"}
            init = {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            }
            assert "result" in await rpc(client, "initialize", init, {})
            a = {"x-nexusai-workspace-id": "ws-a", "mcp-protocol-version": "2025-11-25"}
            b = {"x-nexusai-workspace-id": "ws-b", "mcp-protocol-version": "2025-11-25"}
            call = {
                "name": "notify_customer",
                "arguments": {"ticket_id": "SD-1002", "message": "Limit raised."},
            }
            await rpc(client, "tools/call", call, a)
            listed_a = await rpc(
                client, "tools/call", {"name": "list_notifications", "arguments": {}}, a
            )
            listed_b = await rpc(
                client, "tools/call", {"name": "list_notifications", "arguments": {}}, b
            )
            assert len(listed_a["result"]["structuredContent"]["notifications"]) == 1
            assert listed_b["result"]["structuredContent"]["notifications"] == []
            # DNS rebinding protection: unknown Host headers are refused.
            rebinding = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
                headers={"Host": "evil.example"},
            )
            assert rebinding.status_code in {400, 421}
            assert json.dumps(listed_b)  # serializable


async def test_demo_code_hosting_is_idempotent_per_branch() -> None:
    patch = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-a\n+b\n"
    args = {
        "repository": "banking-api",
        "branch": "nexus/daily-limit",
        "title": "Add limit update",
        "patch": patch,
    }
    async with Client(build_server(Store())) as client:
        first = payload(await client.call_tool("create_pull_request", args))
        again = payload(await client.call_tool("create_pull_request", {**args, "title": "Retry"}))
        listed = payload(
            await client.call_tool("list_pull_requests", {"repository": "banking-api"})
        )
        detail = payload(await client.call_tool("get_pull_request", {"number": 1}))
        bad = await client.call_tool(
            "create_pull_request", {**args, "branch": "other", "patch": "not a diff"}
        )
    assert first["created"] is True
    assert again["created"] is False
    assert again["pull_request"]["number"] == first["pull_request"]["number"] == 1
    assert [p["number"] for p in listed["pull_requests"]] == [1]
    assert detail["pull_request"]["files_changed"] == ["app.py"]
    assert detail["pull_request"]["patch"] == patch
    assert bad.is_error
