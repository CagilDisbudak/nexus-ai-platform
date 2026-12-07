"""Neo4j graph index: the document entity graph for GraphRAG and the code graph projection (ADR-0034, CODE-003).

Both graphs are derived from PostgreSQL and rebuildable (`nexus-knowledge rebuild-graph`). Every node carries
`organization_id` and `workspace_id`, and every query filters both; values are always passed as parameters.
Labels and relationship types that Cypher cannot parameterize come only from fixed allowlists in this module.

Document entity graph (heuristic, model-free extraction, `entities.py`):

    (:Chunk {id, organization_id, workspace_id, knowledge_base_id, document_id, version_id})
        -[:MENTIONS {count}]->
    (:Entity {key, name, aliases, organization_id, workspace_id, knowledge_base_id})
    (:Entity)-[:CO_OCCURS {weight}]-(:Entity)      weight = chunks that mention both

GraphRAG local search: entities named in the question (key or alias), their strongest co-occurring neighbors,
and the chunks that mention them. A chunk scores 1.0 per matched entity it mentions plus 0.3 x the neighbor's
normalized co-occurrence weight per neighbor it mentions; ties go to more mentions, then the chunk ID. Chunks of
superseded versions may linger until cleanup; the retrieval layer's PostgreSQL re-check drops them.

Code graph projection of a repository's current version, explorable in Neo4j Browser (labels Repository, File,
Module, Class, Function, Endpoint, DatabaseModel, Test, Dependency, External; relationships IMPORTS, CONTAINS,
CALLS, EXTENDS, IMPLEMENTS, EXPOSES, REFERENCES, TESTS, DEPENDS_ON with provenance, confidence, and line).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, LiteralString

import neo4j
import structlog
from neo4j.exceptions import (
    DriverError,
    Neo4jError,
    ServiceUnavailable,
    SessionExpired,
    TransientError,
)

from nexus_knowledge.config import Settings
from nexus_knowledge.entities import Entity, query_entities
from nexus_knowledge.models import EDGE_KINDS
from nexus_knowledge.retrieval.base import GraphResult
from nexus_knowledge.vectors import TenantScope

logger = structlog.get_logger(__name__)

NEIGHBOR_WEIGHT = 0.3
MAX_NEIGHBORS = 10
_BATCH = 1000
_EXTERNAL_NAMESPACE = uuid.UUID("7f2e9a4c-1d63-4b8e-9c55-2a6f0e3d8b71")
SYMBOL_LABELS = {
    "module": "Module",
    "class": "Class",
    "function": "Function",
    "method": "Function",
    "endpoint": "Endpoint",
    "model": "DatabaseModel",
    "test": "Test",
}
_RELATIONSHIPS = frozenset(EDGE_KINDS)

SCHEMA: tuple[LiteralString, ...] = (
    "CREATE CONSTRAINT nexus_chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT nexus_entity_key IF NOT EXISTS FOR (e:Entity) "
    "REQUIRE (e.workspace_id, e.knowledge_base_id, e.key) IS UNIQUE",
    "CREATE CONSTRAINT nexus_code_id IF NOT EXISTS FOR (n:Code) REQUIRE n.id IS UNIQUE",
    "CREATE INDEX nexus_chunk_document IF NOT EXISTS FOR (c:Chunk) ON (c.document_id)",
    "CREATE INDEX nexus_chunk_version IF NOT EXISTS FOR (c:Chunk) ON (c.version_id)",
    "CREATE INDEX nexus_entity_scope IF NOT EXISTS FOR (e:Entity) "
    "ON (e.workspace_id, e.knowledge_base_id)",
    "CREATE INDEX nexus_code_repository IF NOT EXISTS FOR (n:Code) ON (n.repository_id)",
)

_REMOVE_ORPHANS: LiteralString = """
MATCH (e:Entity {workspace_id: $ws, knowledge_base_id: $kb})
WHERE e.organization_id = $org AND NOT (e)<-[:MENTIONS]-()
DETACH DELETE e
"""
_CLEAR_CO_OCCURRENCE: LiteralString = """
MATCH (e:Entity {workspace_id: $ws, knowledge_base_id: $kb})-[r:CO_OCCURS]-()
WHERE e.organization_id = $org
DELETE r
"""
_CO_OCCURRENCE: LiteralString = """
MATCH (a:Entity {workspace_id: $ws, knowledge_base_id: $kb})<-[:MENTIONS]-(c:Chunk)-[:MENTIONS]->(b:Entity)
WHERE a.organization_id = $org AND c.organization_id = $org AND c.workspace_id = $ws AND a.key < b.key
WITH a, b, count(c) AS weight
MERGE (a)-[r:CO_OCCURS]-(b)
SET r.weight = weight
"""


class GraphIndexError(RuntimeError):
    """Neo4j is unreachable or rejected the operation (retryable)."""


@dataclass(frozen=True, slots=True)
class GraphChunk:
    chunk_id: uuid.UUID
    entities: list[Entity]


def _tenant(scope: TenantScope) -> dict[str, str]:
    return {"org": str(scope.organization_id), "ws": str(scope.workspace_id)}


def _entity_rows(entities: Sequence[Entity]) -> list[dict[str, Any]]:
    return [
        {
            "key": entity.key,
            "name": entity.name,
            "aliases": sorted({alias.casefold() for alias in entity.aliases}),
            "mentions": entity.mentions,
        }
        for entity in entities
    ]


class GraphStore:
    """Synchronous writer used by the ingestion worker and the rebuild command."""

    def __init__(self, driver: neo4j.Driver, database: str) -> None:
        self._driver = driver
        self._database = database
        self._ready = False

    def close(self) -> None:
        self._driver.close()

    def _write(self, statements: list[tuple[LiteralString, dict[str, Any]]]) -> None:
        def work(tx: neo4j.ManagedTransaction) -> None:
            for query, parameters in statements:
                tx.run(query, parameters).consume()

        try:
            with self._driver.session(database=self._database) as session:
                session.execute_write(work)
        except (ServiceUnavailable, SessionExpired, TransientError, OSError) as exc:
            raise GraphIndexError(f"Neo4j is unavailable: {type(exc).__name__}") from exc
        except Neo4jError as exc:
            raise GraphIndexError(f"Neo4j rejected the operation: {exc.code}") from exc

    def ensure_schema(self) -> None:
        if self._ready:
            return
        for statement in SCHEMA:
            self._write([(statement, {})])
        self._ready = True

    # Document entity graph -------------------------------------------------------------------------------

    def write_version(
        self,
        scope: TenantScope,
        *,
        knowledge_base_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        chunks: list[GraphChunk],
    ) -> None:
        """Replace this version's chunks and mentions, then refresh entities and co-occurrence weights."""
        self.ensure_schema()
        base = {**_tenant(scope), "kb": str(knowledge_base_id)}
        statements: list[tuple[LiteralString, dict[str, Any]]] = [
            (
                "MATCH (c:Chunk {version_id: $version}) "
                "WHERE c.organization_id = $org AND c.workspace_id = $ws DETACH DELETE c",
                {**base, "version": str(version_id)},
            )
        ]
        rows = [
            {"id": str(chunk.chunk_id), "entities": _entity_rows(chunk.entities)}
            for chunk in chunks
        ]
        for start in range(0, len(rows), _BATCH):
            statements.append(
                (
                    """
                    UNWIND $rows AS row
                    CREATE (c:Chunk {id: row.id, organization_id: $org, workspace_id: $ws,
                                     knowledge_base_id: $kb, document_id: $document, version_id: $version})
                    WITH c, row
                    UNWIND row.entities AS item
                    MERGE (e:Entity {workspace_id: $ws, knowledge_base_id: $kb, key: item.key})
                      ON CREATE SET e.organization_id = $org, e.name = item.name, e.aliases = item.aliases
                      ON MATCH SET e.aliases = [a IN coalesce(e.aliases, []) WHERE NOT a IN item.aliases]
                                               + item.aliases
                    CREATE (c)-[:MENTIONS {count: item.mentions}]->(e)
                    """,
                    {
                        **base,
                        "document": str(document_id),
                        "version": str(version_id),
                        "rows": rows[start : start + _BATCH],
                    },
                )
            )
        statements += [
            (_REMOVE_ORPHANS, base),
            (_CLEAR_CO_OCCURRENCE, base),
            (_CO_OCCURRENCE, base),
        ]
        self._write(statements)

    def _delete_chunks(self, scope: TenantScope, field: LiteralString, value: str, kb: str) -> None:
        self.ensure_schema()
        base = {**_tenant(scope), "kb": kb}
        delete = (
            f"MATCH (c:Chunk {{{field}: $value}}) "
            "WHERE c.organization_id = $org AND c.workspace_id = $ws DETACH DELETE c"
        )
        self._write(
            [
                (delete, {**base, "value": value}),
                (_REMOVE_ORPHANS, base),
                (_CLEAR_CO_OCCURRENCE, base),
                (_CO_OCCURRENCE, base),
            ]
        )

    def delete_version(
        self, scope: TenantScope, knowledge_base_id: uuid.UUID, version_id: uuid.UUID
    ) -> None:
        self._delete_chunks(scope, "version_id", str(version_id), str(knowledge_base_id))

    def delete_document(
        self, scope: TenantScope, knowledge_base_id: uuid.UUID, document_id: uuid.UUID
    ) -> None:
        self._delete_chunks(scope, "document_id", str(document_id), str(knowledge_base_id))

    def delete_knowledge_base(self, scope: TenantScope, knowledge_base_id: uuid.UUID) -> None:
        self.ensure_schema()
        self._write(
            [
                (
                    "MATCH (n) WHERE (n:Chunk OR n:Entity) AND n.organization_id = $org "
                    "AND n.workspace_id = $ws AND n.knowledge_base_id = $kb DETACH DELETE n",
                    {**_tenant(scope), "kb": str(knowledge_base_id)},
                )
            ]
        )

    # Code graph projection --------------------------------------------------------------------------------

    def project_repository(
        self,
        scope: TenantScope,
        *,
        repository_id: uuid.UUID,
        repository_name: str,
        version_id: uuid.UUID,
        files: list[dict[str, Any]],
        symbols: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        dependencies: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Replace the repository's projection with one version's graph; returns node and edge counts."""
        self.ensure_schema()
        common = {**_tenant(scope), "repo": str(repository_id), "version": str(version_id)}
        statements: list[tuple[LiteralString, dict[str, Any]]] = [
            (
                "MATCH (n:Code {repository_id: $repo}) "
                "WHERE n.organization_id = $org AND n.workspace_id = $ws DETACH DELETE n",
                common,
            ),
            (
                "CREATE (:Code:Repository {id: $repo, name: $name, organization_id: $org, "
                "workspace_id: $ws, repository_id: $repo, version_id: $version})",
                {**common, "name": repository_name},
            ),
        ]

        def node_rows(label: LiteralString, rows: list[dict[str, Any]]) -> None:
            query = (
                f"UNWIND $rows AS row CREATE (n:Code:{label}) "
                "SET n = row, n.organization_id = $org, n.workspace_id = $ws, "
                "n.repository_id = $repo, n.version_id = $version"
            )
            for start in range(0, len(rows), _BATCH):
                statements.append((query, {**common, "rows": rows[start : start + _BATCH]}))

        def relationship_rows(kind: str, rows: list[dict[str, Any]]) -> None:
            if kind not in _RELATIONSHIPS:
                raise ValueError(f"Unknown relationship type {kind!r}.")
            query = (
                "UNWIND $rows AS row "
                "MATCH (s:Code {id: row.source}) WHERE s.repository_id = $repo "
                "MATCH (t:Code {id: row.target}) WHERE t.repository_id = $repo "
                f"CREATE (s)-[r:{kind}]->(t) SET r.provenance = row.provenance, "
                "r.confidence = row.confidence, r.line = row.line"
            )
            for start in range(0, len(rows), _BATCH):
                statements.append((query, {**common, "rows": rows[start : start + _BATCH]}))

        node_rows("File", files)
        by_label: dict[str, list[dict[str, Any]]] = {}
        for symbol in symbols:
            by_label.setdefault(SYMBOL_LABELS[symbol["kind"]], []).append(symbol)
        for label in sorted(by_label):
            node_rows((label), by_label[label])
        dependency_ids: dict[str, str] = {}
        dependency_rows: list[dict[str, Any]] = []
        for dependency in dependencies:
            key = f"{dependency['ecosystem']}:{dependency['name']}"
            if key in dependency_ids:
                continue
            node_id = str(uuid.uuid5(_EXTERNAL_NAMESPACE, f"{repository_id}:dependency:{key}"))
            dependency_ids[key] = node_id
            dependency_rows.append({**dependency, "id": node_id, "key": key})
        node_rows("Dependency", dependency_rows)
        external_rows: dict[str, dict[str, Any]] = {}
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for edge in edges:
            target = edge["target_symbol_id"] or edge["target_file_id"]
            external = edge["target_external"]
            if target is None and external:
                target = dependency_ids.get(external)
                if target is None:
                    target = str(
                        uuid.uuid5(_EXTERNAL_NAMESPACE, f"{repository_id}:external:{external}")
                    )
                    external_rows.setdefault(target, {"id": target, "name": external})
            if target is None:
                continue
            by_kind.setdefault(edge["kind"], []).append(
                {
                    "source": edge["source_symbol_id"] or edge["source_file_id"],
                    "target": target,
                    "provenance": edge["provenance"],
                    "confidence": edge["confidence"],
                    "line": edge["line"],
                }
            )
        node_rows("External", list(external_rows.values()))
        # Structure: the repository contains its files, and files contain their top-level symbols (nested
        # symbols are contained through CONTAINS edges from the analysis).
        structure = [
            {"source": str(repository_id), "target": f["id"], "provenance": "static", "confidence": 1.0,
             "line": None}
            for f in files
        ] + [
            {"source": s["file_id"], "target": s["id"], "provenance": "static", "confidence": 1.0,
             "line": s["start_line"]}
            for s in symbols
            if s["parent_id"] is None
        ]  # fmt: skip
        by_kind.setdefault("CONTAINS", []).extend(structure)
        for kind in sorted(by_kind):
            relationship_rows(kind, by_kind[kind])
        self._write(statements)
        return {
            "nodes": 1 + len(files) + len(symbols) + len(dependency_rows) + len(external_rows),
            "relationships": sum(len(rows) for rows in by_kind.values()),
        }

    def delete_repository(self, scope: TenantScope, repository_id: uuid.UUID) -> None:
        self.ensure_schema()
        self._write(
            [
                (
                    "MATCH (n:Code {repository_id: $repo}) "
                    "WHERE n.organization_id = $org AND n.workspace_id = $ws DETACH DELETE n",
                    {**_tenant(scope), "repo": str(repository_id)},
                )
            ]
        )


_MATCH_ENTITIES: LiteralString = """
MATCH (e:Entity)
WHERE e.organization_id = $org AND e.workspace_id = $ws AND e.knowledge_base_id IN $kbs
  AND (e.key IN $keys OR any(alias IN coalesce(e.aliases, []) WHERE alias IN $keys))
RETURN e.key AS key, e.name AS name
"""
_NEIGHBORS: LiteralString = """
MATCH (e:Entity)-[r:CO_OCCURS]-(n:Entity)
WHERE e.organization_id = $org AND e.workspace_id = $ws AND e.knowledge_base_id IN $kbs
  AND n.organization_id = $org AND n.workspace_id = $ws AND n.knowledge_base_id IN $kbs
  AND e.key IN $matched AND NOT n.key IN $matched
RETURN n.key AS key, n.name AS name, sum(r.weight) AS weight
ORDER BY weight DESC, key ASC
LIMIT $neighbors
"""
_MENTIONS: LiteralString = """
MATCH (c:Chunk)-[m:MENTIONS]->(e:Entity)
WHERE c.organization_id = $org AND c.workspace_id = $ws AND c.knowledge_base_id IN $kbs
  AND e.organization_id = $org AND e.workspace_id = $ws AND e.key IN $keys
RETURN c.id AS chunk, e.key AS key, m.count AS mentions
"""


def score_chunks(
    mentions: list[tuple[str, str, int]],
    matched: set[str],
    neighbors: dict[str, float],
    limit: int,
) -> list[tuple[uuid.UUID, float]]:
    """GraphRAG chunk scores from (chunk, entity key, mention count) rows (see the module docstring)."""
    strongest = max(neighbors.values(), default=0.0) or 1.0
    scores: dict[str, float] = {}
    counts: dict[str, int] = {}
    for chunk, key, count in mentions:
        if key in matched:
            scores[chunk] = scores.get(chunk, 0.0) + 1.0
        elif key in neighbors:
            scores[chunk] = scores.get(chunk, 0.0) + NEIGHBOR_WEIGHT * neighbors[key] / strongest
        else:
            continue
        counts[chunk] = counts.get(chunk, 0) + int(count or 0)
    ranked = sorted(scores, key=lambda chunk: (-scores[chunk], -counts[chunk], chunk))
    return [(uuid.UUID(chunk), round(scores[chunk], 6)) for chunk in ranked[:limit]]


class GraphSearcher:
    """GraphRAG local search for the API and evaluation runs (implements `GraphSearch`)."""

    def __init__(self, driver: neo4j.AsyncDriver, database: str) -> None:
        self._driver = driver
        self._database = database

    async def _read(self, query: LiteralString, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            records, _, _ = await self._driver.execute_query(
                query, parameters, database_=self._database, routing_=neo4j.RoutingControl.READ
            )
        except (ServiceUnavailable, SessionExpired, TransientError, OSError) as exc:
            raise GraphIndexError(f"Neo4j is unavailable: {type(exc).__name__}") from exc
        return [record.data() for record in records]

    async def search(
        self, scope: TenantScope, knowledge_base_ids: list[uuid.UUID], query: str, limit: int
    ) -> GraphResult:
        keys = query_entities(query)
        if not knowledge_base_ids or not keys:
            return GraphResult([], [], [])
        base = {**_tenant(scope), "kbs": [str(kb) for kb in knowledge_base_ids]}
        matched_rows = await self._read(_MATCH_ENTITIES, {**base, "keys": keys})
        matched = {row["key"]: row["name"] for row in matched_rows}
        if not matched:
            return GraphResult([], [], [])
        neighbor_rows = await self._read(
            _NEIGHBORS, {**base, "matched": list(matched), "neighbors": MAX_NEIGHBORS}
        )
        neighbors = {row["key"]: float(row["weight"]) for row in neighbor_rows}
        names = {**matched, **{row["key"]: row["name"] for row in neighbor_rows}}
        mention_rows = await self._read(_MENTIONS, {**base, "keys": [*matched, *neighbors]})
        ranked = score_chunks(
            [(row["chunk"], row["key"], row["mentions"]) for row in mention_rows],
            set(matched),
            neighbors,
            limit,
        )
        return GraphResult(
            ranked=ranked,
            matched_entities=sorted({names[key] for key in matched}),
            related_entities=[names[key] for key in neighbors],
        )

    async def ping(self) -> bool:
        try:
            await self._driver.verify_connectivity()
        except (
            DriverError,
            Neo4jError,
            OSError,
        ):  # readiness reports the outage; it must not raise
            return False
        return True

    async def close(self) -> None:
        await self._driver.close()


def _auth(settings: Settings) -> tuple[str, str]:
    password = settings.graph_password.get_secret_value() if settings.graph_password else ""
    return (settings.graph_username, password)


def build_graph_store(settings: Settings) -> GraphStore | None:
    if not settings.graph_url:
        return None
    return GraphStore(
        neo4j.GraphDatabase.driver(settings.graph_url, auth=_auth(settings)),
        settings.graph_database,
    )


def build_graph_searcher(settings: Settings) -> GraphSearcher | None:
    if not settings.graph_url:
        return None
    return GraphSearcher(
        neo4j.AsyncGraphDatabase.driver(settings.graph_url, auth=_auth(settings)),
        settings.graph_database,
    )
