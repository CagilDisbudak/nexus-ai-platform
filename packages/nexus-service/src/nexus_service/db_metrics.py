"""Prometheus metrics measured from a service's own database (OBS-002, OBS-003, ADR-0040).

Work that runs in Celery workers (agent executions, tool calls, ingestion) is counted from PostgreSQL, the source of
truth, instead of from per-process counters that a restart or a second worker would split. A background task runs the
configured queries every `interval` seconds; scrapes return the last results, so a scrape never waits for the
database. Values are exact counts and sums from rows; nothing is estimated.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import structlog
from prometheus_client.core import GaugeMetricFamily, Metric, SummaryMetricFamily
from prometheus_client.registry import REGISTRY, Collector
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class GaugeQuery:
    """`sql` returns label columns followed by one numeric value column."""

    name: str
    documentation: str
    labels: tuple[str, ...]
    sql: str


@dataclass(frozen=True)
class SummaryQuery:
    """`sql` returns label columns followed by count and sum columns."""

    name: str
    documentation: str
    labels: tuple[str, ...]
    sql: str


Query = GaugeQuery | SummaryQuery


@dataclass(eq=False)  # hashable by identity: the registry keys collectors
class DatabaseMetrics(Collector):
    queries: Sequence[Query]
    interval: float = 15.0
    rows: dict[str, list[tuple[Any, ...]]] = field(default_factory=dict)
    refreshed_at: float = 0.0
    errors: int = 0

    async def refresh(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        results: dict[str, list[tuple[Any, ...]]] = {}
        async with sessions() as session:
            for query in self.queries:
                results[query.name] = [
                    tuple(row) for row in (await session.execute(text(query.sql))).all()
                ]
        self.rows = results
        self.refreshed_at = time.time()

    async def run(self, sessions: async_sessionmaker[AsyncSession], stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.refresh(sessions)
            except Exception as exc:  # noqa: BLE001 - metrics must not take the service down
                self.errors += 1
                logger.warning("database_metrics_failed", error=repr(exc)[:200])
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self.interval)

    def collect(self) -> Iterator[Metric]:
        for query in self.queries:
            rows = self.rows.get(query.name, [])
            if isinstance(query, GaugeQuery):
                gauge = GaugeMetricFamily(
                    query.name, query.documentation, labels=list(query.labels)
                )
                for row in rows:
                    gauge.add_metric([str(value) for value in row[:-1]], float(row[-1] or 0))
                yield gauge
            else:
                summary = SummaryMetricFamily(
                    query.name, query.documentation, labels=list(query.labels)
                )
                for row in rows:
                    *labels, count, total = row
                    summary.add_metric(
                        [str(value) for value in labels], int(count or 0), float(total or 0)
                    )
                yield summary
        age = GaugeMetricFamily(
            "nexus_db_metrics_age_seconds",
            "Seconds since the database metrics were last refreshed.",
        )
        age.add_metric([], time.time() - self.refreshed_at if self.refreshed_at else float("nan"))
        yield age

    def describe(self) -> Iterable[Metric]:
        return []


def register(metrics: DatabaseMetrics) -> DatabaseMetrics:
    """Register once per process (tests create several apps)."""
    with contextlib.suppress(ValueError):
        REGISTRY.register(metrics)
    return metrics
