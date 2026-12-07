"""Searchers over the derived lexical (Elasticsearch) and graph (Neo4j) indexes (ADR-0034).

`open_searchers` gives a process (the API lifespan, an evaluation worker task) the configured searchers and
closes them afterwards. Unconfigured indexes yield None, which makes the hybrid and GraphRAG strategies report
themselves unavailable.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from nexus_knowledge.config import Settings
from nexus_knowledge.graph_store import build_graph_searcher
from nexus_knowledge.lexical import build_lexical_searcher
from nexus_knowledge.retrieval.base import GraphSearch, LexicalSearch


@asynccontextmanager
async def open_searchers(
    settings: Settings,
) -> AsyncIterator[tuple[LexicalSearch | None, GraphSearch | None]]:
    lexical = build_lexical_searcher(settings)
    graph = build_graph_searcher(settings)
    try:
        yield lexical, graph
    finally:
        if lexical is not None:
            await lexical.close()
        if graph is not None:
            await graph.close()
