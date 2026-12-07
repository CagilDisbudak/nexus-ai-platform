"""Evaluation building blocks at their contracts: delegation requests, dataset files, the real reranker."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import httpx
import pytest

from nexus_knowledge.config import Settings
from nexus_knowledge.evaluation.datasets import DatasetFileError, parse_items
from nexus_knowledge.evaluation.delegation import DelegationClient
from nexus_service.errors import ProblemError


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.anyio
async def test_delegation_request_uses_the_service_token_and_parses_the_grant() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            201,
            json={
                "token": "delegated",
                "delegation_id": "d-1",
                "expires_at": "2026-12-07T20:00:00+00:00",
                "scopes": ["knowledge:query"],
            },
        )

    async with _client(handler) as http:
        client = DelegationClient(http, control_plane_url="http://cp/", service_token="svc")
        workspace = uuid.uuid4()
        grant = await client.delegate(
            "caller-token",
            workspace_id=workspace,
            scopes=["knowledge:query"],
            ttl_seconds=3600,
            reference="evaluation_run:1",
        )
    assert grant.token == "delegated"
    assert grant.scopes == ["knowledge:query"]
    assert grant.expires_at.isoformat() == "2026-12-07T20:00:00+00:00"
    request = seen[0]
    assert str(request.url) == "http://cp/internal/v1/delegations"
    assert request.headers["authorization"] == "Bearer svc"
    assert json.loads(request.content) == {
        "token": "caller-token",
        "workspace_id": str(workspace),
        "scopes": ["knowledge:query"],
        "ttl_seconds": 3600,
        "reference": "evaluation_run:1",
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("response", "status", "code"),
    [
        (
            httpx.Response(403, json={"code": "scope_not_held", "detail": "x"}),
            403,
            "scope_not_held",
        ),
        (httpx.Response(500, text="boom"), 503, "delegation_refused"),
    ],
)
async def test_delegation_refusals_become_problems(
    response: httpx.Response, status: int, code: str
) -> None:
    async with _client(lambda _request: response) as http:
        client = DelegationClient(http, control_plane_url="http://cp", service_token="svc")
        with pytest.raises(ProblemError) as raised:
            await client.delegate(
                "t", workspace_id=uuid.uuid4(), scopes=[], ttl_seconds=60, reference="r"
            )
    assert (raised.value.status, raised.value.code) == (status, code)


@pytest.mark.anyio
async def test_an_unreachable_control_plane_is_reported_as_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with _client(handler) as http:
        client = DelegationClient(http, control_plane_url="http://cp", service_token="svc")
        with pytest.raises(ProblemError) as raised:
            await client.delegate(
                "t", workspace_id=uuid.uuid4(), scopes=[], ttl_seconds=60, reference="r"
            )
    assert raised.value.code == "authorization_unavailable"


@pytest.mark.parametrize(
    ("filename", "content", "code"),
    [
        ("items.txt", b"hello", "unsupported_format"),
        ("items.json", b"{}", "invalid_json"),
        ("items.json", b"[", "invalid_json"),
        ("items.jsonl", b"", "empty_dataset"),
        ("items.csv", b"question,unknown\nWhat?,x\n", "invalid_csv"),
        ("items.csv", b"question,metadata\nWhat?,not json\n", "invalid_rows"),
        ("items.jsonl", b'{"question": "Q", "relevant_documents": "not a list"}\n', "invalid_rows"),
    ],
)
def test_invalid_dataset_files_are_rejected_completely(
    filename: str, content: bytes, code: str
) -> None:
    with pytest.raises(DatasetFileError) as raised:
        parse_items(filename, content)
    assert raised.value.code == code


def test_dataset_format_detection_by_content() -> None:
    assert parse_items("upload", b'[{"question": "Q"}]')[0] == "json"
    assert parse_items("upload", b'{"question": "Q"}\n{"question": "R"}\n')[0] == "jsonl"
    assert parse_items("upload.csv", b"question\nQ\n", "csv")[0] == "csv"


@pytest.mark.skipif(
    os.environ.get("NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS") != "1",
    reason="Set NEXUS_KNOWLEDGE_TEST_REAL_EMBEDDINGS=1 to run the real reranking model.",
)
def test_real_cross_encoder_ranks_the_answering_passage_first() -> None:
    from nexus_knowledge.retrieval.rerank import FastEmbedReranker

    settings = Settings(environment="test")
    reranker = FastEmbedReranker(
        settings.reranker_model, cache_dir=settings.embedding_cache_dir, threads=None
    )
    scores = reranker.score(
        "Who approves an increase of the daily transfer limit?",
        [
            "Passwords need at least 14 characters.",
            "Limit increases need approval by the Chief Risk Officer.",
            "Security audit records are retained for 10 years.",
        ],
    )
    assert scores.index(max(scores)) == 1
    assert reranker.simulated is False
