"""Read-side computations over a version's code graph: file and symbol graphs, change impact, summaries,
dead-code candidates, and semantic code search re-checked in PostgreSQL.

Every query filters by organization, workspace, and version. The graph of one version is loaded into memory
(files, symbols, and edges without file contents) and traversed there.
"""

from __future__ import annotations

import posixpath
import uuid
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

import anyio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.code import LIMITATIONS
from nexus_knowledge.code.schemas import (
    DeadCodeCandidate,
    DependencyOut,
    EndpointOut,
    EntryPointOut,
    GraphEdge,
    GraphNode,
    GraphOut,
    ImpactItem,
    ImpactOut,
    ImpactTarget,
    LanguageStat,
    ModelOut,
    ModuleOut,
    ParseErrorOut,
    SearchHit,
    SearchOut,
    SummaryOut,
    SymbolOut,
    TestsOut,
)
from nexus_knowledge.config import Settings
from nexus_knowledge.embeddings import get_embedder
from nexus_knowledge.models import CodeDependency, CodeEdge, CodeFile, CodeSymbol, RepositoryVersion
from nexus_knowledge.vectors import TenantScope, VectorIndex

MAX_NODES = 500
MAX_IMPACT_ITEMS = 500
_FILE_EDGE_KINDS = {"IMPORTS", "REFERENCES"}
_IMPACT_EXCLUDED = {"CONTAINS", "DEPENDS_ON"}
_STATIC_REFERENCE_KINDS = {"CALLS", "IMPORTS", "EXPOSES", "REFERENCES", "EXTENDS", "IMPLEMENTS"}
_DEAD_CODE_KINDS = {"function", "method", "class"}

Node = tuple[str, uuid.UUID]


@dataclass(frozen=True, slots=True)
class FileRow:
    id: uuid.UUID
    path: str
    language: str | None
    role: str
    line_count: int
    parse_status: str
    parse_error_count: int


@dataclass(frozen=True, slots=True)
class SymbolRow:
    id: uuid.UUID
    file_id: uuid.UUID
    parent_id: uuid.UUID | None
    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    signature: str
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class EdgeRow:
    kind: str
    source_file_id: uuid.UUID
    source_symbol_id: uuid.UUID | None
    target_file_id: uuid.UUID | None
    target_symbol_id: uuid.UUID | None
    target_external: str | None
    provenance: str
    confidence: float


@dataclass
class GraphData:
    version_id: uuid.UUID
    files: dict[uuid.UUID, FileRow]
    symbols: dict[uuid.UUID, SymbolRow]
    edges: list[EdgeRow]
    by_path: dict[str, FileRow] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_path = {row.path: row for row in self.files.values()}

    def symbol_out(self, symbol: SymbolRow) -> SymbolOut:
        file = self.files[symbol.file_id]
        return SymbolOut(
            id=symbol.id,
            kind=symbol.kind,
            name=symbol.name,
            qualified_name=symbol.qualified_name,
            path=file.path,
            language=file.language,
            start_line=symbol.start_line,
            end_line=symbol.end_line,
            signature=symbol.signature,
            parent_id=symbol.parent_id,
            details=symbol.details,
        )


def analysis_version_id(version: RepositoryVersion) -> uuid.UUID:
    """Deduplicated versions reuse the analysis of the identical earlier version."""
    return version.deduplicated_from_id or version.id


async def load_graph(session: AsyncSession, version: RepositoryVersion) -> GraphData:
    version_id = analysis_version_id(version)
    scope = (version.organization_id, version.workspace_id)
    files = await session.execute(
        select(
            CodeFile.id, CodeFile.path, CodeFile.language, CodeFile.role, CodeFile.line_count,
            CodeFile.parse_status, CodeFile.parse_error_count,
        ).where(
            CodeFile.version_id == version_id,
            CodeFile.organization_id == scope[0],
            CodeFile.workspace_id == scope[1],
        )
    )  # fmt: skip
    symbols = await session.execute(
        select(
            CodeSymbol.id, CodeSymbol.file_id, CodeSymbol.parent_id, CodeSymbol.kind, CodeSymbol.name,
            CodeSymbol.qualified_name, CodeSymbol.start_line, CodeSymbol.end_line, CodeSymbol.signature,
            CodeSymbol.details,
        ).where(
            CodeSymbol.version_id == version_id,
            CodeSymbol.organization_id == scope[0],
            CodeSymbol.workspace_id == scope[1],
        )
    )  # fmt: skip
    edges = await session.execute(
        select(
            CodeEdge.kind, CodeEdge.source_file_id, CodeEdge.source_symbol_id, CodeEdge.target_file_id,
            CodeEdge.target_symbol_id, CodeEdge.target_external, CodeEdge.provenance, CodeEdge.confidence,
        ).where(
            CodeEdge.version_id == version_id,
            CodeEdge.organization_id == scope[0],
            CodeEdge.workspace_id == scope[1],
        )
    )  # fmt: skip
    return GraphData(
        version_id=version_id,
        files={row.id: FileRow(**row._mapping) for row in files},
        symbols={row.id: SymbolRow(**row._mapping) for row in symbols},
        edges=[EdgeRow(**row._mapping) for row in edges],
    )


# Graphs ---------------------------------------------------------------------------------------------------
def _file_node(file: FileRow) -> GraphNode:
    return GraphNode(
        id=str(file.id), kind="file", label=file.path, path=file.path, language=file.language
    )


def file_graph(data: GraphData, limit: int = MAX_NODES) -> GraphOut:
    """Files with aggregated cross-file IMPORTS and REFERENCES edges, and manifests with DEPENDS_ON edges to
    their declared dependencies."""
    aggregated: dict[tuple[str, str, str], list[Any]] = {}
    for edge in data.edges:
        if (
            edge.kind in _FILE_EDGE_KINDS
            and edge.target_file_id
            and edge.target_file_id != edge.source_file_id
        ):
            key = (str(edge.source_file_id), str(edge.target_file_id), edge.kind)
        elif edge.kind == "DEPENDS_ON" and edge.target_external:
            key = (str(edge.source_file_id), f"dependency:{edge.target_external}", edge.kind)
        else:
            continue
        entry = aggregated.setdefault(key, [False, 0.0, 0])
        entry[0] = entry[0] or edge.provenance == "static"
        entry[1] = max(entry[1], edge.confidence)
        entry[2] += 1
    candidates: dict[str, GraphNode] = {
        str(file.id): _file_node(file)
        for file in data.files.values()
        if file.language is not None or file.role == "manifest"
    }
    for _, target, kind in aggregated:
        if kind == "DEPENDS_ON":
            label = target.removeprefix("dependency:")
            candidates[target] = GraphNode(
                id=target, kind="dependency", label=label, path=None, language=None
            )
    degree: Counter[str] = Counter()
    for source, target, _ in aggregated:
        degree[source] += 1
        degree[target] += 1
    ordered = sorted(candidates, key=lambda node: (-degree[node], candidates[node].label))
    selected = set(ordered[:limit])
    edges = [
        GraphEdge(
            source=source,
            target=target,
            kind=kind,
            provenance="static" if static else "inferred",
            confidence=round(confidence, 2),
            weight=count,
        )
        for (source, target, kind), (static, confidence, count) in sorted(aggregated.items())
        if source in selected and target in selected
    ]
    nodes = sorted(
        (candidates[node] for node in selected), key=lambda node: (node.kind, node.label)
    )
    return GraphOut(
        version_id=data.version_id,
        level="file",
        nodes=nodes,
        edges=edges,
        truncated=len(candidates) > limit,
    )


def _symbol_node(data: GraphData, symbol: SymbolRow) -> GraphNode:
    file = data.files[symbol.file_id]
    return GraphNode(
        id=str(symbol.id),
        kind=symbol.kind,
        label=symbol.name,
        path=file.path,
        language=file.language,
        line=symbol.start_line,
    )


def symbol_graph(
    data: GraphData, focus: set[uuid.UUID] | None, depth: int, limit: int = MAX_NODES
) -> GraphOut:
    """Symbols and the relationships between them, around `focus` (breadth-first in both directions) or, without
    a focus, the most connected symbols."""
    symbol_edges = [e for e in data.edges if e.source_symbol_id and e.target_symbol_id]
    neighbours: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for edge in symbol_edges:
        if edge.source_symbol_id is not None and edge.target_symbol_id is not None:
            neighbours[edge.source_symbol_id].add(edge.target_symbol_id)
            neighbours[edge.target_symbol_id].add(edge.source_symbol_id)
    truncated = False
    if focus:
        selected = [s for s in focus if s in data.symbols][:limit]
        seen = set(selected)
        frontier = list(selected)
        for _ in range(depth):
            following = []
            for node in frontier:
                for neighbour in sorted(neighbours[node]):
                    if neighbour in seen:
                        continue
                    if len(seen) >= limit:
                        truncated = True
                        break
                    seen.add(neighbour)
                    following.append(neighbour)
            frontier = following
    else:
        ranked = sorted(
            (s for s in data.symbols.values() if s.kind != "module"),
            key=lambda s: (-len(neighbours[s.id]), s.qualified_name),
        )
        truncated = len(ranked) > limit
        seen = {s.id for s in ranked[:limit]}
    edges = [
        GraphEdge(
            source=str(e.source_symbol_id),
            target=str(e.target_symbol_id),
            kind=e.kind,
            provenance="static" if e.provenance == "static" else "inferred",
            confidence=e.confidence,
        )
        for e in symbol_edges
        if e.source_symbol_id in seen and e.target_symbol_id in seen
    ]
    nodes = sorted(
        (_symbol_node(data, data.symbols[s]) for s in seen),
        key=lambda n: (n.path or "", n.line or 0),
    )
    return GraphOut(
        version_id=data.version_id, level="symbol", nodes=nodes, edges=edges, truncated=truncated
    )


def descendants(data: GraphData, root: uuid.UUID) -> set[uuid.UUID]:
    children: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for symbol in data.symbols.values():
        if symbol.parent_id is not None:
            children[symbol.parent_id].append(symbol.id)
    found = {root}
    stack = [root]
    while stack:
        for child in children[stack.pop()]:
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


# Impact ---------------------------------------------------------------------------------------------------
def _reach(
    reverse: dict[Node, list[tuple[Node, str, str]]],
    seeds: set[Node],
    depth: int,
    static_only: bool,
) -> dict[Node, tuple[int, set[str]]]:
    reached: dict[Node, tuple[int, set[str]]] = {}
    queue: deque[tuple[Node, int]] = deque((seed, 0) for seed in seeds)
    while queue:
        node, distance = queue.popleft()
        if distance >= depth:
            continue
        for source, kind, provenance in reverse.get(node, []):
            if static_only and provenance != "static":
                continue
            if source in seeds:
                continue
            if source in reached:
                if reached[source][0] == distance + 1:
                    reached[source][1].add(kind)
                continue
            reached[source] = (distance + 1, {kind})
            queue.append((source, distance + 1))
    return reached


def _impact_item(data: GraphData, node: Node, distance: int, via: set[str]) -> ImpactItem:
    kind, identifier = node
    if kind == "f":
        file = data.files[identifier]
        return ImpactItem(id=str(identifier), kind="file", name=posixpath.basename(file.path),
                          qualified_name=None, path=file.path, line=None, distance=distance, via=sorted(via))  # fmt: skip
    symbol = data.symbols[identifier]
    return ImpactItem(
        id=str(identifier),
        kind=symbol.kind,
        name=symbol.name,
        qualified_name=symbol.qualified_name,
        path=data.files[symbol.file_id].path,
        line=symbol.start_line,
        distance=distance,
        via=sorted(via),
    )


def impact(data: GraphData, target: ImpactTarget, seeds: set[Node], depth: int) -> ImpactOut:
    """What depends on the target, transitively (reverse edges up to `depth`), split by provenance."""
    reverse: dict[Node, list[tuple[Node, str, str]]] = defaultdict(list)
    for edge in data.edges:
        if edge.kind in _IMPACT_EXCLUDED:
            continue
        if edge.target_symbol_id is not None:
            destination: Node = ("s", edge.target_symbol_id)
        elif edge.target_file_id is not None:
            destination = ("f", edge.target_file_id)
        else:
            continue
        source: Node = (
            ("s", edge.source_symbol_id) if edge.source_symbol_id else ("f", edge.source_file_id)
        )
        reverse[destination].append((source, edge.kind, edge.provenance))
    static = _reach(reverse, seeds, depth, static_only=True)
    everything = _reach(reverse, seeds, depth, static_only=False)

    def items(nodes: dict[Node, tuple[int, set[str]]]) -> list[ImpactItem]:
        built = [_impact_item(data, node, distance, via) for node, (distance, via) in nodes.items()]
        return sorted(built, key=lambda i: (i.distance, i.path, i.line or 0, i.name))

    static_items = items(static)
    inferred_items = items({n: v for n, v in everything.items() if n not in static})
    combined = static_items + inferred_items
    truncated = len(static_items) > MAX_IMPACT_ITEMS or len(inferred_items) > MAX_IMPACT_ITEMS
    return ImpactOut(
        version_id=data.version_id,
        target=target,
        depth=depth,
        static=static_items[:MAX_IMPACT_ITEMS],
        inferred=inferred_items[:MAX_IMPACT_ITEMS],
        files=sorted({item.path for item in combined}),
        tests=[item for item in combined if item.kind == "test"][:MAX_IMPACT_ITEMS],
        endpoints=[item for item in combined if item.kind == "endpoint"][:MAX_IMPACT_ITEMS],
        truncated=truncated,
    )


# Summary --------------------------------------------------------------------------------------------------
def _modules(data: GraphData) -> list[ModuleOut]:
    code = [f for f in data.files.values() if f.language is not None]
    depth = 1
    if len({f.path.split("/", 1)[0] for f in code if "/" in f.path}) == 1:
        depth = 2  # everything lives under one top-level directory: describe the level below it
    groups: dict[str, list[FileRow]] = defaultdict(list)
    for file in code:
        directory = "/".join(file.path.split("/")[:-1][:depth]) or "."
        groups[directory].append(file)
    return [
        ModuleOut(
            name=name, files=len(files), languages=sorted({f.language for f in files if f.language})
        )
        for name, files in sorted(groups.items())
    ]


def dead_code_candidates(data: GraphData, limit: int = 200) -> list[DeadCodeCandidate]:
    static_refs: set[uuid.UUID] = set()
    inferred_refs: Counter[uuid.UUID] = Counter()
    external_base: set[uuid.UUID] = set()
    for edge in data.edges:
        if edge.target_symbol_id is not None and edge.kind in _STATIC_REFERENCE_KINDS | {"TESTS"}:
            if edge.provenance == "static" and edge.kind in _STATIC_REFERENCE_KINDS:
                static_refs.add(edge.target_symbol_id)
            else:
                inferred_refs[edge.target_symbol_id] += 1
        if (
            edge.kind in {"EXTENDS", "IMPLEMENTS"}
            and edge.target_external
            and edge.source_symbol_id
        ):
            external_base.add(edge.source_symbol_id)
    candidates = []
    for symbol in data.symbols.values():
        file = data.files[symbol.file_id]
        parent = data.symbols.get(symbol.parent_id) if symbol.parent_id else None
        if (
            symbol.kind not in _DEAD_CODE_KINDS
            or symbol.id in static_refs
            or file.role == "test"
            or "/migrations/" in f"/{file.path}"
            or (symbol.name.startswith("__") and symbol.name.endswith("__"))
            or symbol.name in {"main", "<anonymous>"}
            or symbol.details.get("decorators")
            or symbol.details.get("exported")
            or symbol.id in external_base
            or (
                parent is not None
                and (parent.id in external_base or parent.details.get("interface"))
            )
            or symbol.details.get("interface")
        ):
            continue
        candidates.append(
            DeadCodeCandidate(
                symbol_id=symbol.id,
                kind=symbol.kind,
                name=symbol.name,
                qualified_name=symbol.qualified_name,
                path=file.path,
                line=symbol.start_line,
                inferred_references=inferred_refs[symbol.id],
                reason=(
                    "No static references in the repository"
                    + (" (only inferred references)." if inferred_refs[symbol.id] else ".")
                ),
            )
        )
    candidates.sort(key=lambda c: (c.inferred_references, c.path, c.line))
    return candidates[:limit]


def summary(
    data: GraphData,
    version: RepositoryVersion,
    dependencies: list[CodeDependency],
) -> SummaryOut:
    languages: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for file in data.files.values():
        if file.language:
            languages[file.language][0] += 1
            languages[file.language][1] += file.line_count
    symbol_counts = Counter(s.kind for s in data.symbols.values())
    edge_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"static": 0, "inferred": 0})
    for edge in data.edges:
        edge_counts[edge.kind][edge.provenance] += 1
    endpoints = [
        EndpointOut(
            symbol_id=s.id,
            method=str(s.details.get("method", "ANY")),
            route=str(s.details.get("route", s.name)),
            framework=str(s.details.get("framework", "")),
            handler=s.details.get("handler"),
            path=data.files[s.file_id].path,
            line=s.start_line,
        )
        for s in data.symbols.values()
        if s.kind == "endpoint"
    ]
    models = [
        ModelOut(symbol_id=s.id, name=s.name, qualified_name=s.qualified_name,
                 framework=s.details.get("framework"), path=data.files[s.file_id].path, line=s.start_line)
        for s in data.symbols.values() if s.kind == "model"
    ]  # fmt: skip
    tests = [s for s in data.symbols.values() if s.kind == "test" and not s.details.get("suite")]
    stats = version.stats or {}
    return SummaryOut(
        repository_id=version.repository_id,
        version_id=version.id,
        version_number=version.number,
        commit_sha=version.commit_sha,
        content_hash=version.content_hash,
        languages=sorted(
            (LanguageStat(language=k, files=v[0], lines=v[1]) for k, v in languages.items()),
            key=lambda item: -item.files,
        ),
        counts={
            "files": len(data.files),
            "source_files": sum(1 for f in data.files.values() if f.role == "source"),
            "test_files": sum(1 for f in data.files.values() if f.role == "test"),
            "lines": sum(f.line_count for f in data.files.values()),
            "symbols": dict(sorted(symbol_counts.items())),
            "edges": dict(sorted(edge_counts.items())),
            "dependencies": len(dependencies),
            "unresolved_calls": stats.get("unresolved_calls", 0),
            "search_chunks": stats.get("search_chunks", 0),
        },
        modules=_modules(data),
        endpoints=sorted(endpoints, key=lambda e: (e.route, e.method)),
        models=sorted(models, key=lambda m: m.qualified_name),
        tests=TestsOut(
            count=len(tests),
            files=sorted(f.path for f in data.files.values() if f.role == "test"),
        ),
        dependencies=sorted(
            (
                DependencyOut(
                    ecosystem=d.ecosystem,
                    name=d.name,
                    version_spec=d.version_spec,
                    scope=d.scope,
                    manifest=d.manifest_path,
                )
                for d in dependencies
            ),
            key=lambda d: (d.ecosystem, d.name),
        ),
        entry_points=[EntryPointOut(**entry) for entry in stats.get("entry_points", [])],
        configuration_files=sorted(f.path for f in data.files.values() if f.role == "config"),
        dead_code_candidates=dead_code_candidates(data),
        parse_errors=[
            ParseErrorOut(path=f.path, status=f.parse_status, errors=f.parse_error_count)
            for f in sorted(data.files.values(), key=lambda f: f.path)
            if f.parse_status in {"partial", "failed"}
        ],
        skipped_files=dict(stats.get("skipped", {})),
        limitations=list(LIMITATIONS),
    )


# Search ---------------------------------------------------------------------------------------------------
async def search_code(
    session: AsyncSession,
    settings: Settings,
    index: VectorIndex,
    version: RepositoryVersion,
    query: str,
    *,
    top_k: int,
    score_threshold: float | None,
) -> SearchOut:
    if not version.collection or not version.embedding_backend or not version.embedding_model:
        return SearchOut(version_id=version.id, query=query, results=[], embedding_model=None,
                         embedding_simulated=False)  # fmt: skip
    embedder = get_embedder(settings, version.embedding_backend, version.embedding_model)
    vector = await anyio.to_thread.run_sync(embedder.embed_query, query)
    analysis_id = analysis_version_id(version)
    scope = TenantScope(version.organization_id, version.workspace_id)

    def run() -> list[Any]:
        return index.search_scoped(
            version.collection or "",
            scope,
            vector=vector,
            match={"repository_id": str(version.repository_id), "version_id": str(analysis_id)},
            limit=top_k * 2,
            score_threshold=score_threshold,
        )

    hits = await anyio.to_thread.run_sync(run)
    scores = {hit.chunk_id: hit.score for hit in hits}
    tenant = (
        CodeFile.organization_id == version.organization_id,
        CodeFile.workspace_id == version.workspace_id,
        CodeFile.version_id == analysis_id,
    )
    results: list[SearchHit] = []
    if scores:
        # Defense in depth: every hit must exist in PostgreSQL for this tenant and version.
        symbol_rows = await session.execute(
            select(CodeSymbol, CodeFile)
            .join(CodeFile, CodeFile.id == CodeSymbol.file_id)
            .where(
                CodeSymbol.id.in_(list(scores)),
                CodeSymbol.organization_id == version.organization_id,
                CodeSymbol.workspace_id == version.workspace_id,
                CodeSymbol.version_id == analysis_id,
                *tenant,
            )
        )
        for symbol, file in symbol_rows:
            lines = file.content.splitlines()
            snippet = "\n".join(
                lines[symbol.start_line - 1 : min(symbol.end_line, symbol.start_line + 29)]
            )
            data = GraphData(version_id=analysis_id, files={}, symbols={}, edges=[])
            data.files[file.id] = FileRow(file.id, file.path, file.language, file.role, file.line_count,
                                          file.parse_status, file.parse_error_count)  # fmt: skip
            row = SymbolRow(symbol.id, symbol.file_id, symbol.parent_id, symbol.kind, symbol.name,
                            symbol.qualified_name, symbol.start_line, symbol.end_line, symbol.signature,
                            symbol.details)  # fmt: skip
            results.append(
                SearchHit(score=round(scores[symbol.id], 4), kind="symbol", path=file.path,
                          language=file.language, start_line=symbol.start_line, end_line=symbol.end_line,
                          snippet=snippet, symbol=data.symbol_out(row))
            )  # fmt: skip
        file_rows = await session.execute(
            select(CodeFile).where(CodeFile.id.in_(list(scores)), *tenant)
        )
        for file in file_rows.scalars():
            lines = file.content.splitlines()
            results.append(
                SearchHit(score=round(scores[file.id], 4), kind="file", path=file.path,
                          language=file.language, start_line=1, end_line=max(len(lines), 1),
                          snippet="\n".join(lines[:30]), symbol=None)
            )  # fmt: skip
    results.sort(key=lambda hit: (-hit.score, hit.path, hit.start_line))
    return SearchOut(
        version_id=version.id,
        query=query,
        results=results[:top_k],
        embedding_model=version.embedding_model,
        embedding_simulated=embedder.simulated,
    )
