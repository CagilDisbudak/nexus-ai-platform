"""Workflow worker metrics (OBS-003, ADR-0040): jobs, Kafka consumer lag, dead letters, pending approvals."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

from nexus_service.db_metrics import DatabaseMetrics, GaugeQuery, register
from nexus_service.observability import LATENCY_BUCKETS

JOBS = Counter(
    "nexus_workflow_jobs_total",
    "Flowable external jobs handled, by topic and outcome (completed, replayed, waiting, retrying, error_routed, ...).",
    ["topic", "outcome"],
)
JOB_DURATION = Histogram(
    "nexus_workflow_job_duration_seconds",
    "Job handling duration by topic.",
    ["topic"],
    buckets=LATENCY_BUCKETS,
)
KAFKA_LAG = Gauge(
    "nexus_kafka_consumer_lag",
    "Messages not yet consumed (high watermark minus position) per topic partition.",
    ["topic", "partition", "group"],
)
EVENTS = Counter(
    "nexus_kafka_events_total",
    "Kafka events handled by outcome (applied, duplicate, dead_lettered).",
    ["topic", "outcome"],
)

METRICS = register(
    DatabaseMetrics(
        [
            GaugeQuery(
                "nexus_dead_letters",
                "Dead letters by status (open letters need attention).",
                ("status",),
                "SELECT status, count(*) FROM dead_letters GROUP BY status",
            ),
            GaugeQuery(
                "nexus_workflow_pending_approvals",
                "Human Approval nodes by correlation status.",
                ("status",),
                "SELECT status, count(*) FROM pending_approvals GROUP BY status",
            ),
        ]
    )
)
