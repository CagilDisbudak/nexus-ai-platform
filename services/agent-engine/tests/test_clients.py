"""HTTP contracts of the control plane, LLM gateway, and knowledge engine clients."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from nexus_agents.clients import ControlPlaneClient, GatewayClient, KnowledgeClient, UpstreamError
from nexus_service.errors import ProblemError

pytestmark = pytest.mark.anyio
Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_delegation_request_and_errors() -> None:
    seen: list[httpx.Request] = []

    def ok(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201,
            json={
                "token": "d",
                "delegation_id": "x",
                "expires_at": "2026-12-06T12:00:00+00:00",
                "scopes": ["model:invoke"],
            },
        )

    workspace = uuid.uuid4()
    async with _client(ok) as http:
        client = ControlPlaneClient(http, base_url="http://cp/", service_token="svc")
        delegation = await client.delegate(
            "user-token",
            workspace_id=workspace,
            scopes=["model:invoke"],
            ttl_seconds=600,
            reference="exec",
        )
    assert delegation.token == "d"
    assert delegation.scopes == ["model:invoke"]
    assert str(seen[0].url) == "http://cp/internal/v1/delegations"
    assert seen[0].headers["Authorization"] == "Bearer svc"
    assert json.loads(seen[0].content) == {
        "token": "user-token",
        "workspace_id": str(workspace),
        "scopes": ["model:invoke"],
        "ttl_seconds": 600,
        "reference": "exec",
    }

    for status, expected in ((403, 403), (500, 503)):
        async with _client(
            lambda _r, s=status: httpx.Response(s, json={"code": "scope_not_held", "detail": "no"})
        ) as http:
            with pytest.raises(ProblemError) as caught:
                await ControlPlaneClient(http, base_url="http://cp", service_token="svc").delegate(
                    "t", workspace_id=workspace, scopes=[], ttl_seconds=60, reference="r"
                )
        assert caught.value.status == expected

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with _client(down) as http:
        with pytest.raises(ProblemError) as caught:
            await ControlPlaneClient(http, base_url="http://cp", service_token="svc").delegate(
                "t", workspace_id=workspace, scopes=[], ttl_seconds=60, reference="r"
            )
    assert caught.value.code == "authorization_unavailable"


async def test_gateway_reply_parsing_and_errors() -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer delegation"
        return httpx.Response(
            200,
            json={
                "model": "local-model",
                "choices": [
                    {
                        "message": {"content": None, "tool_calls": [{"id": "c"}]},
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
                "nexus": {
                    "model_alias": "local",
                    "simulated": False,
                    "cost": {"amount_usd": "0.0001", "basis": "list_price"},
                    "warnings": ["w"],
                },
            },
        )

    async with _client(ok) as http:
        reply = await GatewayClient(http, "http://gw").complete(
            "delegation", {"messages": []}, timeout=5
        )
    assert (reply.content, reply.tool_calls, reply.model_alias) == ("", [{"id": "c"}], "local")
    assert (reply.prompt_tokens, reply.completion_tokens, reply.cost_usd, reply.warnings) == (
        12,
        3,
        "0.0001",
        ["w"],
    )

    async with _client(lambda _r: httpx.Response(200, json={"choices": []})) as http:
        empty = await GatewayClient(http, "http://gw").complete("t", {}, timeout=5)
    assert (empty.content, empty.cost_basis, empty.prompt_tokens) == ("", "none", 0)

    async with _client(
        lambda _r: httpx.Response(429, json={"code": "rate_limited", "detail": "slow down"})
    ) as http:
        with pytest.raises(UpstreamError) as caught:
            await GatewayClient(http, "http://gw").complete("t", {}, timeout=5)
    assert caught.value.retryable
    assert caught.value.code == "rate_limited"

    async with _client(lambda _r: httpx.Response(403, text="<html>forbidden</html>")) as http:
        with pytest.raises(UpstreamError) as caught:
            await GatewayClient(http, "http://gw").complete("t", {}, timeout=5)
    assert not caught.value.retryable
    assert caught.value.code == "llm_gateway_error"

    for error, code in (
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectError("down"), "connection_error"),
    ):

        def fail(request: httpx.Request, exc: Exception = error) -> httpx.Response:
            raise exc

        async with _client(fail) as http:
            with pytest.raises(UpstreamError) as caught:
                await GatewayClient(http, "http://gw").complete("t", {}, timeout=5)
        assert caught.value.code == code
        assert caught.value.retryable


async def test_knowledge_search_contract() -> None:
    bodies: list[dict[str, object]] = []

    def ok(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"status": "answered", "sources": []})

    workspace, kb = uuid.uuid4(), uuid.uuid4()
    async with _client(ok) as http:
        client = KnowledgeClient(http, "http://kn/")
        await client.search(
            "t", workspace_id=workspace, query="refunds", top_k=3, knowledge_base_ids=[kb]
        )
        await client.search(
            "t", workspace_id=workspace, query="refunds", top_k=3, knowledge_base_ids=[]
        )
    assert bodies[0] == {
        "workspace_id": str(workspace),
        "question": "refunds",
        "mode": "extractive",
        "top_k": 3,
        "knowledge_base_ids": [str(kb)],
    }
    assert "knowledge_base_ids" not in bodies[1]

    async with _client(
        lambda _r: httpx.Response(404, json={"code": "not_found", "detail": "nope"})
    ) as http:
        with pytest.raises(UpstreamError) as caught:
            await KnowledgeClient(http, "http://kn").search(
                "t", workspace_id=workspace, query="q", top_k=1, knowledge_base_ids=[]
            )
    assert caught.value.code == "not_found"

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with _client(down) as http:
        with pytest.raises(UpstreamError) as caught:
            await KnowledgeClient(http, "http://kn").search(
                "t", workspace_id=workspace, query="q", top_k=1, knowledge_base_ids=[]
            )
    assert caught.value.code == "connection_error"


async def test_code_sandbox_and_approval_clients() -> None:
    from nexus_agents.clients import CodeClient, ControlPlaneClient, SandboxClient

    seen: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append(
            (
                request.method,
                request.url.path + ("?" + request.url.query.decode() if request.url.query else ""),
                body,
            )
        )
        if request.url.path.endswith("/missing"):
            return httpx.Response(404, json={"code": "not_found", "detail": "No."})
        return httpx.Response(200, json={"id": "x", "ok": True})

    repo, box, approval = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with _client(handler) as http:
        code = CodeClient(http, "http://kn/")
        await code.repository("t", repo)
        await code.summary("t", repo)
        await code.tree("t", repo)
        await code.file("t", repo, "a.py")
        await code.search("t", repo, "limit", 3)
        await code.impact("t", repo, {"path": "a.py"})
        sandboxes = SandboxClient(http, "http://sb")
        await sandboxes.create("t", workspace_id=repo, repository_id=repo, execution_id=box)
        await sandboxes.file("t", box, "a.py")
        await sandboxes.write("t", box, "a.py", "x")
        await sandboxes.patch("t", box, "diff")
        await sandboxes.run("t", box, "commit", "msg")
        control = ControlPlaneClient(http, base_url="http://cp", service_token="svc")
        await control.create_approval("t", workspace_id=repo, idempotency_key="k")
        await control.consume_approval(approval, "t", "h")
        await control.approval(approval)
        await control.cancel_approval(approval, "stop")
        with pytest.raises(UpstreamError) as caught:
            await code._request("GET", "/missing", "t")
    assert caught.value.code == "not_found"
    paths = [(m, p) for m, p, _ in seen]
    assert ("GET", f"/api/v1/knowledge/repositories/{repo}/files?path=a.py") in paths
    assert ("POST", f"/api/v1/knowledge/repositories/{repo}/search") in paths
    assert ("POST", "/api/v1/sandboxes") in paths
    assert ("PUT", f"/api/v1/sandboxes/{box}/files") in paths
    assert ("POST", f"/api/v1/sandboxes/{box}/runs") in paths
    assert ("POST", f"/internal/v1/approvals/{approval}/consume") in paths
    run_body = next(b for m, p, b in seen if p.endswith("/runs"))
    assert run_body == {"command": "commit", "message": "msg"}

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with _client(down) as http:
        for call_ in (
            lambda: SandboxClient(http, "http://sb").run("t", box, "tests"),
            lambda: ControlPlaneClient(
                http, base_url="http://cp", service_token="s"
            ).create_approval("t", workspace_id=repo),
            lambda: ControlPlaneClient(
                http, base_url="http://cp", service_token="s"
            ).consume_approval(approval, "t", "h"),
            lambda: ControlPlaneClient(http, base_url="http://cp", service_token="s").approval(
                approval
            ),
        ):
            with pytest.raises(UpstreamError) as caught:
                await call_()
            assert caught.value.code == "connection_error"


async def test_sandbox_creation_waits_while_another_call_builds_it() -> None:
    from nexus_agents.clients import SandboxClient

    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(409, json={"code": "sandbox_creating", "detail": "Building."})
        return httpx.Response(200, json={"id": "s", "status": "ready"})

    workspace = uuid.uuid4()
    async with _client(handler) as http:
        client = SandboxClient(http, "http://sb")
        created = await client.create(
            "t",
            workspace_id=workspace,
            repository_id=workspace,
            execution_id=workspace,
            poll_seconds=0.01,
        )
        assert created["status"] == "ready"
        assert attempts["n"] == 3
        attempts["n"] = -100
        with pytest.raises(UpstreamError) as caught:
            await client.create(
                "t",
                workspace_id=workspace,
                repository_id=workspace,
                execution_id=workspace,
                wait_seconds=0.02,
                poll_seconds=0.01,
            )
        assert caught.value.code == "sandbox_creating"
