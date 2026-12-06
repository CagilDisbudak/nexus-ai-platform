"""LiteLLM adapter over real HTTP against an in-process OpenAI-compatible server (no mocking of LiteLLM)."""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from nexus_gateway.config import Settings
from nexus_gateway.main import create_app
from nexus_gateway.providers.discovery import discover_models
from nexus_gateway.providers.litellm_provider import LiteLLMProvider
from nexus_gateway.providers.types import (
    ChatRequest,
    ContentDelta,
    ErrorKind,
    ProviderError,
    StreamFinished,
)
from tests.conftest import FakeAuthorizer, Tenant, add_principal, auth

pytestmark = pytest.mark.anyio
FAKE = {"mode": "ok", "calls": 0}


def _fake_provider() -> FastAPI:
    app = FastAPI()

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [
                {"id": "qwen-test", "object": "model"},
                {"id": "nomic-embed", "object": "model"},
            ],
        }

    @app.get("/api/v0/models")
    async def native_models() -> dict[str, Any]:
        return {
            "data": [
                {"id": "qwen-test", "type": "llm", "state": "loaded", "max_context_length": 32768},
                {"id": "nomic-embed", "type": "embeddings", "state": "not-loaded"},
            ]
        }

    @app.post("/v1/chat/completions", response_model=None)
    async def completions(request: Request) -> Any:
        body = await request.json()
        FAKE["calls"] = int(FAKE["calls"]) + 1
        FAKE["last_body"] = body
        mode = FAKE["mode"]
        if mode == "reasoning" and not body.get("stream"):
            return {
                "id": "chatcmpl-r",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "reasoning_content": "private thoughts",
                        },
                        "finish_reason": "length",
                    }
                ],
                "usage": {
                    "prompt_tokens": 9,
                    "completion_tokens": 40,
                    "total_tokens": 49,
                    "completion_tokens_details": {"reasoning_tokens": 40},
                },
            }
        if mode == "rate_limit":
            return JSONResponse(
                {"error": {"message": "slow down", "type": "rate_limit_error"}},
                status_code=429,
                headers={"Retry-After": "2"},
            )
        if mode == "server_error":
            return JSONResponse(
                {"error": {"message": "internal failure", "type": "server_error"}}, status_code=500
            )
        if mode == "unauthorized":
            return JSONResponse(
                {"error": {"message": "invalid api key", "type": "invalid_request_error"}},
                status_code=401,
            )
        if body.get("stream"):

            async def events() -> AsyncIterator[str]:
                base = {
                    "id": "chatcmpl-x",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": body["model"],
                }
                if mode == "reasoning":
                    reasoning = {
                        **base,
                        "choices": [
                            {
                                "index": 0,
                                "delta": {"reasoning_content": "thinking"},
                                "finish_reason": None,
                            }
                        ],
                    }
                    yield "data: " + json.dumps(reasoning) + "\n\n"
                for piece in ("Hel", "lo"):
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                **base,
                                "choices": [
                                    {"index": 0, "delta": {"content": piece}, "finish_reason": None}
                                ],
                            }
                        )
                        + "\n\n"
                    )
                yield (
                    "data: "
                    + json.dumps(
                        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                    )
                    + "\n\n"
                )
                yield (
                    "data: "
                    + json.dumps(
                        {
                            **base,
                            "choices": [],
                            "usage": {
                                "prompt_tokens": 11,
                                "completion_tokens": 2,
                                "total_tokens": 13,
                            },
                        }
                    )
                    + "\n\n"
                )
                yield "data: [DONE]\n\n"

            return StreamingResponse(events(), media_type="text/event-stream")
        return {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Hello from the fake provider"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16},
        }

    return app


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def fake_server() -> Iterator[str]:
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            _fake_provider(), host="127.0.0.1", port=port, log_level="warning", lifespan="off"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("fake provider did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/v1"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _reset_fake() -> None:
    FAKE.update(mode="ok", calls=0, last_body={})


def _request() -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": "Say hello"}], max_tokens=32)


@pytest.mark.parametrize("kind", ["openai_compatible", "lm_studio"])
async def test_completion_and_usage(fake_server: str, kind: str) -> None:
    provider = LiteLLMProvider(
        kind=kind, model="qwen-test", base_url=fake_server, api_key=None, timeout=5
    )
    result = await provider.complete(_request())
    assert result.content == "Hello from the fake provider"
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.estimated) == (
        11,
        5,
        False,
    )


async def test_streaming_deltas_and_usage(fake_server: str) -> None:
    provider = LiteLLMProvider(
        kind="openai_compatible", model="qwen-test", base_url=fake_server, api_key=None, timeout=5
    )
    events = [event async for event in provider.stream(_request())]
    assert [e.text for e in events if isinstance(e, ContentDelta)] == ["Hel", "lo"]
    finished = events[-1]
    assert isinstance(finished, StreamFinished)
    assert finished.finish_reason == "stop"
    assert (finished.usage.input_tokens, finished.usage.output_tokens) == (11, 2)


@pytest.mark.parametrize(
    ("mode", "kind", "retryable"),
    [
        ("rate_limit", ErrorKind.RATE_LIMITED, True),
        ("server_error", ErrorKind.UNAVAILABLE, True),
        ("unauthorized", ErrorKind.AUTH, False),
    ],
)
async def test_http_errors_are_classified(
    fake_server: str, mode: str, kind: ErrorKind, retryable: bool
) -> None:
    FAKE["mode"] = mode
    provider = LiteLLMProvider(
        kind="openai_compatible",
        model="qwen-test",
        base_url=fake_server,
        api_key="sk-test",
        timeout=5,
    )
    with pytest.raises(ProviderError) as error:
        await provider.complete(_request())
    assert error.value.kind is kind
    assert error.value.retryable is retryable
    assert (
        FAKE["calls"] == 1
    )  # LiteLLM's internal retries are disabled; the gateway owns retry policy
    if mode == "rate_limit":
        assert error.value.retry_after == 2.0


async def test_connection_failures_are_retryable() -> None:
    provider = LiteLLMProvider(
        kind="lm_studio",
        model="qwen-test",
        base_url=f"http://127.0.0.1:{_free_port()}/v1",
        api_key=None,
        timeout=3,
    )
    with pytest.raises(ProviderError) as error:
        await provider.complete(_request())
    assert error.value.kind is ErrorKind.CONNECTION
    assert error.value.retryable


async def test_lm_studio_discovery_filters_embeddings_and_reads_context(fake_server: str) -> None:
    provider = SimpleNamespace(kind="lm_studio", base_url=fake_server, timeout_seconds=10)
    async with httpx.AsyncClient() as client:
        models = await discover_models(provider, None, client)  # type: ignore[arg-type]
    assert [m.provider_model for m in models] == ["qwen-test"]
    assert models[0].loaded is True
    assert models[0].context_window == 32768


async def test_gateway_falls_back_from_failing_http_provider(
    fake_server: str, settings: Settings
) -> None:
    """Full path: gateway → LiteLLM → HTTP provider failing with 500 → retries → fallback to a local model."""
    app = create_app(settings.model_copy(update={"allow_loopback_providers": True}))
    async with app.router.lifespan_context(app):
        authorizer = FakeAuthorizer()
        app.state.gateway.authorizer = authorizer
        organization_id, workspace_id = uuid.uuid4(), uuid.uuid4()
        token, _ = add_principal(
            authorizer, organization_id=organization_id, workspaces={workspace_id: "internal"}
        )
        tenant = Tenant(organization_id, workspace_id, uuid.uuid4(), token, uuid.uuid4())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway.test"
        ) as client:
            base = f"/api/v1/organizations/{organization_id}"
            http_provider = (
                await client.post(
                    f"{base}/model-providers",
                    json={"name": "Fake LM Studio", "kind": "lm_studio", "base_url": fake_server},
                    headers=auth(token),
                )
            ).json()
            sim = (
                await client.post(
                    f"{base}/model-providers",
                    json={"name": "Sim", "kind": "deterministic"},
                    headers=auth(token),
                )
            ).json()
            await client.post(
                f"{base}/models",
                json={
                    "provider_id": http_provider["id"],
                    "alias": "lmstudio-qwen",
                    "provider_model": "qwen-test",
                    "max_retries": 1,
                },
                headers=auth(token),
            )
            await client.post(
                f"{base}/models",
                json={"provider_id": sim["id"], "alias": "sim", "provider_model": "echo-1"},
                headers=auth(token),
            )

            ok = (
                await client.post(
                    "/api/v1/llm/chat/completions",
                    json={
                        "workspace_id": str(workspace_id),
                        "model": "lmstudio-qwen",
                        "messages": [{"role": "user", "content": "hi"}],
                    },
                    headers=auth(token),
                )
            ).json()
            assert ok["choices"][0]["message"]["content"] == "Hello from the fake provider"
            assert ok["nexus"]["simulated"] is False

            FAKE["mode"], FAKE["calls"] = "server_error", 0
            fallback = (
                await client.post(
                    "/api/v1/llm/chat/completions",
                    json={
                        "workspace_id": str(tenant.workspace_id),
                        "model": "lmstudio-qwen",
                        "fallbacks": ["sim"],
                        "messages": [{"role": "user", "content": "hi"}],
                    },
                    headers=auth(token),
                )
            ).json()
            assert fallback["model"] == "sim"
            assert fallback["nexus"]["simulated"] is True
            assert fallback["nexus"]["route"][0] == {
                "model": "lmstudio-qwen",
                "provider_kind": "lm_studio",
                "outcome": "unavailable",
                "tries": 2,
                "detail": fallback["nexus"]["route"][0]["detail"],
            }
            assert FAKE["calls"] == 2
        from sqlalchemy import text

        async with app.state.gateway.sessions() as session, session.begin():
            await session.execute(
                text(
                    "TRUNCATE providers, models, usage_records, outbox_events, budget_reservations CASCADE"
                )
            )


async def test_reasoning_effort_is_forwarded_and_reasoning_is_never_exposed(
    fake_server: str,
) -> None:
    FAKE["mode"] = "reasoning"
    provider = LiteLLMProvider(
        kind="lm_studio", model="qwen-test", base_url=fake_server, api_key=None, timeout=5
    )
    request = ChatRequest(
        messages=[{"role": "user", "content": "Think hard"}], max_tokens=40, reasoning_effort="low"
    )
    result = await provider.complete(request)
    assert FAKE["last_body"]["reasoning_effort"] == "low"
    assert result.content == ""
    assert "private thoughts" not in str(result)
    assert result.usage.reasoning_tokens == 40
    assert any("hidden reasoning" in warning for warning in result.warnings)


async def test_stream_signals_reasoning_without_content(fake_server: str) -> None:
    FAKE["mode"] = "reasoning"
    provider = LiteLLMProvider(
        kind="openai_compatible", model="qwen-test", base_url=fake_server, api_key=None, timeout=5
    )
    events = [event async for event in provider.stream(_request())]
    kinds = [type(event).__name__ for event in events]
    assert kinds[0] == "ReasoningProgress"
    assert kinds.count("ReasoningProgress") == 1
    assert "thinking" not in str(events)
