"""Elasticsearch lexical index of chunk text (RAG-002 full-text indexing, RAG-006 Hybrid, ADR-0034).

One index holds the searchable chunks (kind `chunk` or `child`) of every knowledge base. It is derived data: the
ingestion pipeline writes it after Qdrant, and `nexus-knowledge rebuild-lexical` recreates it from PostgreSQL.
Every search filters organization, workspace, and knowledge bases in a `bool.filter` that callers cannot change
(RAG-008), and hits are re-checked in PostgreSQL by the retrieval layer like every other index.

The REST API is used directly over httpx: four endpoints (index, bulk, delete-by-query, search) do not justify a
client dependency. Transport errors and server errors raise `LexicalIndexError`, which ingestion treats as
retryable.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import structlog

from nexus_knowledge.config import Settings
from nexus_knowledge.retrieval.base import Ranked
from nexus_knowledge.vectors import TenantScope

logger = structlog.get_logger(__name__)
_BATCH = 500
_TIMEOUT = httpx.Timeout(30.0)

MAPPING: dict[str, Any] = {
    "settings": {"number_of_shards": 1, "number_of_replicas": 0},
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "organization_id": {"type": "keyword"},
            "workspace_id": {"type": "keyword"},
            "knowledge_base_id": {"type": "keyword"},
            "document_id": {"type": "keyword"},
            "version_id": {"type": "keyword"},
            "chunk_id": {"type": "keyword"},
            "text": {
                "type": "text",
                "analyzer": "standard",
                "fields": {"english": {"type": "text", "analyzer": "english"}},
            },
            "section": {"type": "text", "analyzer": "standard"},
        },
    },
}


class LexicalIndexError(RuntimeError):
    """Elasticsearch is unreachable or rejected the operation (retryable)."""


@dataclass(frozen=True, slots=True)
class LexicalChunk:
    chunk_id: uuid.UUID
    text: str
    section: str


def _auth(settings: Settings) -> httpx.BasicAuth | None:
    if settings.lexical_password is None:
        return None
    return httpx.BasicAuth(settings.lexical_username, settings.lexical_password.get_secret_value())


def _tenant_filter(scope: TenantScope, knowledge_base_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
    return [
        {"term": {"organization_id": str(scope.organization_id)}},
        {"term": {"workspace_id": str(scope.workspace_id)}},
        {"terms": {"knowledge_base_id": [str(kb) for kb in knowledge_base_ids]}},
    ]


def _check(response: httpx.Response, operation: str) -> dict[str, Any]:
    if response.status_code >= 300:
        raise LexicalIndexError(
            f"Elasticsearch {operation} failed with {response.status_code}: {response.text[:300]}"
        )
    body: dict[str, Any] = response.json()
    return body


def search_body(
    scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
) -> dict[str, Any]:
    return {
        "size": limit,
        "_source": ["chunk_id"],
        "track_total_hits": False,
        "query": {
            "bool": {
                "filter": _tenant_filter(scope, knowledge_base_ids),
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            "fields": ["text", "text.english", "section"],
                            "type": "most_fields",
                        }
                    }
                ],
            }
        },
        "sort": [{"_score": "desc"}, {"chunk_id": "asc"}],
    }


def _ranked(body: dict[str, Any]) -> Ranked:
    return [
        (uuid.UUID(hit["_source"]["chunk_id"]), float(hit["_score"] or 0.0))
        for hit in body.get("hits", {}).get("hits", [])
    ]


class LexicalIndex:
    """Synchronous writer used by the ingestion worker and the rebuild command."""

    def __init__(self, client: httpx.Client, index: str) -> None:
        self._client = client
        self._index = index
        self._ready = False

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._client.request(method, f"/{self._index}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise LexicalIndexError(f"Elasticsearch is unreachable: {type(exc).__name__}") from exc

    def ensure_index(self) -> None:
        if self._ready:
            return
        response = self._request("HEAD", "")
        if response.status_code == 404:
            created = self._request("PUT", "", json=MAPPING)
            if created.status_code >= 300 and "resource_already_exists" not in created.text:
                _check(created, "index creation")
        elif response.status_code >= 300:
            _check(response, "index check")
        self._ready = True

    def index_chunks(
        self,
        scope: TenantScope,
        *,
        knowledge_base_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        chunks: list[LexicalChunk],
    ) -> None:
        self.ensure_index()
        for start in range(0, len(chunks), _BATCH):
            lines: list[str] = []
            for chunk in chunks[start : start + _BATCH]:
                lines.append(json.dumps({"index": {"_id": str(chunk.chunk_id)}}))
                lines.append(
                    json.dumps(
                        {
                            "organization_id": str(scope.organization_id),
                            "workspace_id": str(scope.workspace_id),
                            "knowledge_base_id": str(knowledge_base_id),
                            "document_id": str(document_id),
                            "version_id": str(version_id),
                            "chunk_id": str(chunk.chunk_id),
                            "text": chunk.text,
                            "section": chunk.section,
                        },
                        ensure_ascii=False,
                    )
                )
            response = self._request(
                "POST",
                "/_bulk?refresh=wait_for",
                content=("\n".join(lines) + "\n").encode(),
                headers={"Content-Type": "application/x-ndjson"},
            )
            body = _check(response, "bulk indexing")
            if body.get("errors"):
                failed = [
                    item["index"].get("error", {}).get("type", "error")
                    for item in body.get("items", [])
                    if item.get("index", {}).get("status", 200) >= 300
                ]
                raise LexicalIndexError(
                    f"Elasticsearch rejected {len(failed)} chunk(s): {failed[:3]}"
                )

    def _delete(self, scope: TenantScope, field: str, value: uuid.UUID) -> None:
        self.ensure_index()
        query = {
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"organization_id": str(scope.organization_id)}},
                        {"term": {"workspace_id": str(scope.workspace_id)}},
                        {"term": {field: str(value)}},
                    ]
                }
            }
        }
        response = self._request(
            "POST", "/_delete_by_query?refresh=true&conflicts=proceed", json=query
        )
        _check(response, "deletion")

    def delete_version(self, scope: TenantScope, version_id: uuid.UUID) -> None:
        self._delete(scope, "version_id", version_id)

    def delete_document(self, scope: TenantScope, document_id: uuid.UUID) -> None:
        self._delete(scope, "document_id", document_id)

    def delete_knowledge_base(self, scope: TenantScope, knowledge_base_id: uuid.UUID) -> None:
        self._delete(scope, "knowledge_base_id", knowledge_base_id)

    def search(
        self, scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
    ) -> Ranked:
        if not knowledge_base_ids or not query.strip():
            return []
        self.ensure_index()
        response = self._request(
            "POST", "/_search", json=search_body(scope, knowledge_base_ids, query, limit)
        )
        return _ranked(_check(response, "search"))


class LexicalSearcher:
    """Asynchronous BM25 search for the API and evaluation runs (implements `LexicalSearch`)."""

    def __init__(self, client: httpx.AsyncClient, index: str) -> None:
        self._client = client
        self._index = index

    async def search(
        self, scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
    ) -> Ranked:
        if not knowledge_base_ids or not query.strip():
            return []
        try:
            response = await self._client.post(
                f"/{self._index}/_search", json=search_body(scope, knowledge_base_ids, query, limit)
            )
        except httpx.HTTPError as exc:
            raise LexicalIndexError(f"Elasticsearch is unreachable: {type(exc).__name__}") from exc
        if response.status_code == 404:
            return []  # nothing indexed yet
        return _ranked(_check(response, "search"))

    async def ping(self) -> bool:
        try:
            response = await self._client.get("/_cluster/health")
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def close(self) -> None:
        await self._client.aclose()


def build_lexical_index(settings: Settings) -> LexicalIndex | None:
    if not settings.lexical_url:
        return None
    client = httpx.Client(base_url=settings.lexical_url, auth=_auth(settings), timeout=_TIMEOUT)
    return LexicalIndex(client, settings.lexical_index)


def build_lexical_searcher(settings: Settings) -> LexicalSearcher | None:
    if not settings.lexical_url:
        return None
    client = httpx.AsyncClient(
        base_url=settings.lexical_url, auth=_auth(settings), timeout=_TIMEOUT
    )
    return LexicalSearcher(client, settings.lexical_index)
