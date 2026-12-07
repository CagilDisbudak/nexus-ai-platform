"""Qdrant access with mandatory tenant scope (RAG-008, ADR-0019).

Every method takes a `TenantScope`, and the index — never the caller — writes the organization and
workspace into point payloads and into every filter. There is no method that searches, writes, or deletes
without a scope. Results are checked again against PostgreSQL by the retriever (defense in depth).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from nexus_knowledge.metrics import VECTOR_DURATION

_TENANT_FIELDS = ("organization_id", "workspace_id")
_KEYWORD_FIELDS = ("knowledge_base_id", "document_id", "version_id")
CODE_KEYWORD_FIELDS = ("repository_id", "version_id", "file_id", "kind")


class VectorIndexError(RuntimeError):
    """Qdrant is unreachable or rejected the operation (retryable)."""


@dataclass(frozen=True, slots=True)
class TenantScope:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID

    def must(self) -> list[qm.Condition]:
        return [
            qm.FieldCondition(
                key="organization_id", match=qm.MatchValue(value=str(self.organization_id))
            ),
            qm.FieldCondition(
                key="workspace_id", match=qm.MatchValue(value=str(self.workspace_id))
            ),
        ]


@dataclass(frozen=True, slots=True)
class VectorPoint:
    chunk_id: uuid.UUID
    vector: list[float]
    knowledge_base_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    chunk_index: int


@dataclass(frozen=True, slots=True)
class ScopedPoint:
    """A point with free-form payload; the index adds the tenant fields itself (they cannot be overridden)."""

    point_id: uuid.UUID
    vector: list[float]
    payload: dict[str, str | int]


@dataclass(frozen=True, slots=True)
class VectorHit:
    chunk_id: uuid.UUID
    score: float


class VectorIndex:
    def __init__(self, client: QdrantClient) -> None:
        self._client = client
        self._ready: set[str] = set()

    def _call(self, operation: str, function: Any, /, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            result = function(**kwargs)
        except Exception as exc:
            VECTOR_DURATION.labels(operation, "error").observe(time.perf_counter() - started)
            raise VectorIndexError(
                f"Qdrant {operation} failed: {type(exc).__name__}: {exc}"
            ) from exc
        VECTOR_DURATION.labels(operation, "ok").observe(time.perf_counter() - started)
        return result

    def ensure_collection(
        self, name: str, dimension: int, keyword_fields: tuple[str, ...] = _KEYWORD_FIELDS
    ) -> None:
        if name in self._ready:
            return
        if not self._call("collection check", self._client.collection_exists, collection_name=name):
            try:
                self._client.create_collection(
                    collection_name=name,
                    vectors_config=qm.VectorParams(size=dimension, distance=qm.Distance.COSINE),
                )
            except Exception as exc:
                # A concurrent worker may have created it first.
                if not self._client.collection_exists(collection_name=name):
                    raise VectorIndexError(f"Cannot create collection {name}: {exc}") from exc
            for field in _TENANT_FIELDS:
                self._call(
                    "payload index",
                    self._client.create_payload_index,
                    collection_name=name,
                    field_name=field,
                    field_schema=qm.KeywordIndexParams(
                        type=qm.KeywordIndexType.KEYWORD, is_tenant=field == "organization_id"
                    ),
                )
            for field in keyword_fields:
                self._call(
                    "payload index",
                    self._client.create_payload_index,
                    collection_name=name,
                    field_name=field,
                    field_schema=qm.PayloadSchemaType.KEYWORD,
                )
        info = self._call("collection info", self._client.get_collection, collection_name=name)
        size = info.config.params.vectors.size
        if size != dimension:
            raise VectorIndexError(
                f"Collection {name} stores {size}-dimensional vectors, not {dimension}."
            )
        self._ready.add(name)

    def upsert(self, name: str, scope: TenantScope, points: list[VectorPoint]) -> None:
        if not points:
            return
        self._call(
            "upsert",
            self._client.upsert,
            collection_name=name,
            wait=True,
            points=[
                qm.PointStruct(
                    id=str(point.chunk_id),
                    vector=point.vector,
                    payload={
                        "organization_id": str(scope.organization_id),
                        "workspace_id": str(scope.workspace_id),
                        "knowledge_base_id": str(point.knowledge_base_id),
                        "document_id": str(point.document_id),
                        "version_id": str(point.version_id),
                        "chunk_index": point.chunk_index,
                    },
                )
                for point in points
            ],
        )

    def upsert_scoped(self, name: str, scope: TenantScope, points: list[ScopedPoint]) -> None:
        if not points:
            return
        tenant = {
            "organization_id": str(scope.organization_id),
            "workspace_id": str(scope.workspace_id),
        }
        self._call(
            "upsert",
            self._client.upsert,
            collection_name=name,
            wait=True,
            points=[
                qm.PointStruct(
                    id=str(point.point_id), vector=point.vector, payload={**point.payload, **tenant}
                )
                for point in points
            ],
        )

    def search_scoped(
        self,
        name: str,
        scope: TenantScope,
        *,
        vector: list[float],
        match: dict[str, str],
        limit: int,
        score_threshold: float | None = None,
    ) -> list[VectorHit]:
        """Search within the tenant scope plus exact payload matches (for example repository and version)."""
        if not self._call("collection check", self._client.collection_exists, collection_name=name):
            return []
        conditions: list[qm.Condition] = [*scope.must()]
        conditions += [
            qm.FieldCondition(key=key, match=qm.MatchValue(value=value))
            for key, value in match.items()
            if key not in _TENANT_FIELDS
        ]
        response = self._call(
            "search",
            self._client.query_points,
            collection_name=name,
            query=vector,
            query_filter=qm.Filter(must=conditions),
            limit=limit,
            score_threshold=score_threshold,
            with_payload=False,
        )
        return [
            VectorHit(chunk_id=uuid.UUID(str(point.id)), score=float(point.score))
            for point in response.points
        ]

    def delete_where(self, name: str, scope: TenantScope, field: str, value: uuid.UUID) -> None:
        """Delete the tenant's points whose payload `field` equals `value`."""
        self._delete(name, scope, field, value)

    def _delete(self, name: str, scope: TenantScope, field: str, value: uuid.UUID) -> None:
        if not self._call("collection check", self._client.collection_exists, collection_name=name):
            return
        self._call(
            "delete",
            self._client.delete,
            collection_name=name,
            wait=True,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(
                    must=[
                        *scope.must(),
                        qm.FieldCondition(key=field, match=qm.MatchValue(value=str(value))),
                    ]
                )
            ),
        )

    def delete_version(self, name: str, scope: TenantScope, version_id: uuid.UUID) -> None:
        self._delete(name, scope, "version_id", version_id)

    def delete_document(self, name: str, scope: TenantScope, document_id: uuid.UUID) -> None:
        self._delete(name, scope, "document_id", document_id)

    def delete_knowledge_base(
        self, name: str, scope: TenantScope, knowledge_base_id: uuid.UUID
    ) -> None:
        self._delete(name, scope, "knowledge_base_id", knowledge_base_id)

    def search(
        self,
        name: str,
        scope: TenantScope,
        *,
        knowledge_base_ids: list[uuid.UUID],
        vector: list[float],
        limit: int,
        score_threshold: float,
    ) -> list[VectorHit]:
        if not knowledge_base_ids:
            return []
        if not self._call("collection check", self._client.collection_exists, collection_name=name):
            return []
        response = self._call(
            "search",
            self._client.query_points,
            collection_name=name,
            query=vector,
            query_filter=qm.Filter(
                must=[
                    *scope.must(),
                    qm.FieldCondition(
                        key="knowledge_base_id",
                        match=qm.MatchAny(any=[str(kb) for kb in knowledge_base_ids]),
                    ),
                ]
            ),
            limit=limit,
            score_threshold=score_threshold,
            with_payload=False,
        )
        return [
            VectorHit(chunk_id=uuid.UUID(str(point.id)), score=float(point.score))
            for point in response.points
        ]

    def count_collections(self) -> int:
        """Readiness check: lists collections (no tenant data)."""
        return len(self._call("collections", self._client.get_collections).collections)

    def count(self, name: str, scope: TenantScope) -> int:
        """Points stored for a tenant (used by tests and diagnostics)."""
        if not self._call("collection check", self._client.collection_exists, collection_name=name):
            return 0
        result = self._call(
            "count",
            self._client.count,
            collection_name=name,
            count_filter=qm.Filter(must=scope.must()),
            exact=True,
        )
        return int(result.count)


def build_vector_index(url: str, api_key: str | None) -> VectorIndex:
    return VectorIndex(QdrantClient(url=url, api_key=api_key, timeout=30, prefer_grpc=False))
