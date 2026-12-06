"""HTTP contract of the control plane approval client."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable

import httpx
import pytest

from nexus_hub.approvals import ApprovalClient
from nexus_service.errors import ProblemError

pytestmark = pytest.mark.anyio


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> ApprovalClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ApprovalClient(http, base_url="http://cp/", service_token="svc")


async def test_create_and_consume_requests() -> None:
    seen: list[httpx.Request] = []

    def ok(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201 if request.url.path.endswith("approvals") else 200,
            json={"id": "a", "status": "pending"},
        )

    client = _client(ok)
    workspace = uuid.uuid4()
    created = await client.create(
        "user-token", workspace_id=workspace, idempotency_key="k", action_hash="h"
    )
    approval = uuid.uuid4()
    await client.consume(approval, "user-token", "h")
    assert created["status"] == "pending"
    assert str(seen[0].url) == "http://cp/internal/v1/approvals"
    assert seen[0].headers["Authorization"] == "Bearer svc"
    assert json.loads(seen[0].content) == {
        "token": "user-token",
        "workspace_id": str(workspace),
        "idempotency_key": "k",
        "action_hash": "h",
    }
    assert str(seen[1].url) == f"http://cp/internal/v1/approvals/{approval}/consume"
    assert json.loads(seen[1].content) == {"token": "user-token", "action_hash": "h"}


async def test_problems_are_passed_on() -> None:
    def rejected(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"code": "approval_rejected", "detail": "No.", "decision_comment": "Too risky."},
        )

    with pytest.raises(ProblemError) as caught:
        await _client(rejected).consume(uuid.uuid4(), "t", "h")
    assert (caught.value.status, caught.value.code) == (409, "approval_rejected")
    assert caught.value.extra == {"decision_comment": "Too risky."}

    for response in (httpx.Response(500, text="boom"), httpx.Response(502, json={"code": "x"})):
        with pytest.raises(ProblemError) as caught:
            await _client(lambda _r, resp=response: resp).create("t", workspace_id=uuid.uuid4())
        assert caught.value.code == "approval_service_unavailable"

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProblemError) as caught:
        await _client(down).create("t", workspace_id=uuid.uuid4())
    assert caught.value.status == 503
