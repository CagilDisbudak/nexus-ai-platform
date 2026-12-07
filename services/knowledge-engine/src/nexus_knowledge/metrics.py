"""Knowledge engine metrics (OBS-002, OBS-003, ADR-0040).

In-process histograms for work done in this process (retrieval strategies, Qdrant calls), and counts measured from the
`nexus_knowledge` database for work done by the worker (ingestion, evaluation runs).
"""

from __future__ import annotations

from prometheus_client import Counter, Histogram

from nexus_service.db_metrics import DatabaseMetrics, GaugeQuery, register
from nexus_service.observability import LATENCY_BUCKETS

RETRIEVAL_DURATION = Histogram(
    "nexus_retrieval_duration_seconds",
    "Retrieval duration by strategy (without answer generation).",
    ["strategy"],
    buckets=LATENCY_BUCKETS,
)
RETRIEVAL_ERRORS = Counter(
    "nexus_retrieval_errors_total",
    "Retrievals that failed or were unavailable, by strategy.",
    ["strategy"],
)
VECTOR_DURATION = Histogram(
    "nexus_vector_store_duration_seconds",
    "Qdrant call duration by operation and outcome.",
    ["operation", "outcome"],
    buckets=LATENCY_BUCKETS,
)

METRICS = register(
    DatabaseMetrics(
        [
            GaugeQuery(
                "nexus_knowledge_document_versions",
                "Document versions by ingestion status (pending and processing are the ingestion backlog).",
                ("status",),
                "SELECT status, count(*) FROM document_versions GROUP BY status",
            ),
            GaugeQuery(
                "nexus_knowledge_repository_versions",
                "Code repository versions by indexing status.",
                ("status",),
                "SELECT status, count(*) FROM code_repository_versions GROUP BY status",
            ),
            GaugeQuery(
                "nexus_evaluation_runs",
                "RAG evaluation runs by status.",
                ("status",),
                "SELECT status, count(*) FROM evaluation_runs GROUP BY status",
            ),
        ]
    )
)
