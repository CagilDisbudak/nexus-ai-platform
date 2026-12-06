"""HTTP contracts of the control plane, LLM gateway, and knowledge engine clients."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable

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
