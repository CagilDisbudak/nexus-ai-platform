"""Generate the provisioned Grafana dashboards (ADR-0042). Run after changing a panel:

    uv run python infrastructure/observability/grafana/build_dashboards.py

Every panel queries measured series; SLO targets come from `nexus:slo_target:*` recording rules and are drawn as dashed
lines named "Target (configured)".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).parent / "dashboards"
TARGET_STYLE = {
    "matcher": {"id": "byRegexp", "options": "Target.*"},
    "properties": [
        {"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [10, 10]}},
        {"id": "color", "value": {"mode": "fixed", "fixedColor": "orange"}},
    ],
}


def target(expr: str, legend: str, ref: str = "A") -> dict[str, Any]:
    return {
        "datasource": {"type": "prometheus", "uid": "prometheus"},
        "expr": expr,
        "legendFormat": legend,
        "refId": ref,
    }


def panel(title: str, targets: list[dict[str, Any]], *, unit: str = "short", kind: str = "timeseries",
          w: int = 12, h: int = 8, description: str = "") -> dict[str, Any]:  # fmt: skip
    body: dict[str, Any] = {
        "type": kind,
        "title": title,
        "description": description,
        "datasource": {"type": "prometheus", "uid": "prometheus"},
        "targets": [{**item, "refId": chr(ord("A") + index)} for index, item in enumerate(targets)],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": [TARGET_STYLE]},
        "gridPos": {"w": w, "h": h},
        "options": {"legend": {"displayMode": "table", "placement": "bottom"}},
    }
    return body


def dashboard(uid: str, title: str, panels: list[dict[str, Any]]) -> dict[str, Any]:
    x = y = 0
    for index, item in enumerate(panels):
        width, height = item["gridPos"]["w"], item["gridPos"]["h"]
        if x + width > 24:
            x, y = 0, y + height
        item["gridPos"].update({"x": x, "y": y})
        item["id"] = index + 1
        x += width
    return {
        "uid": uid,
        "title": title,
        "tags": ["nexusai"],
        "timezone": "browser",
        "schemaVersion": 39,
        "refresh": "30s",
        "time": {"from": "now-1h", "to": "now"},
        "panels": panels,
    }


PLATFORM = dashboard(
    "nexus-platform",
    "NexusAI · Platform and SLOs",
    [
        panel(
            "Request rate by service",
            [target("sum by (service) (rate(nexus_http_requests_total[5m]))", "{{service}}")],
            unit="reqps",
        ),
        panel(
            "Error rate (5xx) by service",
            [
                target(
                    'sum by (service) (rate(nexus_http_requests_total{status=~"5.."}[5m]))',
                    "{{service}}",
                )
            ],
            unit="reqps",
        ),
        panel(
            "Availability (measured) vs target",
            [
                target("nexus:sli_availability:ratio_rate5m", "{{service}} (measured, 5m)"),
                target("nexus:slo_target:availability", "Target (configured)"),
            ],
            unit="percentunit",
            description="Measured: share of non-5xx responses. The dashed line is the configured objective, not a measurement.",
        ),
        panel(
            "Latency p95 (measured) vs target",
            [
                target("nexus:sli_latency_p95:seconds_5m", "{{service}} p95"),
                target("nexus:slo_target:latency_p95_seconds", "Target (configured)"),
            ],
            unit="s",
        ),
        panel(
            "Latency p50 / p99",
            [
                target("nexus:sli_latency_p50:seconds_5m", "{{service}} p50"),
                target("nexus:sli_latency_p99:seconds_5m", "{{service}} p99"),
            ],
            unit="s",
        ),
        panel(
            "30-day availability (measured)",
            [target("nexus:sli_availability:ratio_rate30d", "{{service}}")],
            unit="percentunit",
            kind="stat",
        ),
        panel("Services up", [target('up{job=~"nexus.*"}', "{{service}}")], kind="stat", w=24, h=4),
    ],
)

INFRASTRUCTURE = dashboard(
    "nexus-infrastructure",
    "NexusAI · Infrastructure",
    [
        panel(
            "PostgreSQL connections by database",
            [target("sum by (datname) (pg_stat_database_numbackends)", "{{datname}}")],
        ),
        panel(
            "RabbitMQ queue depth",
            [target("sum by (queue) (rabbitmq_detailed_queue_messages)", "{{queue}}")],
        ),
        panel(
            "Celery workers (queue consumers)",
            [target("sum by (queue) (rabbitmq_detailed_queue_consumers)", "{{queue}}")],
            description="Consumers per queue: a worker that stops consuming disappears here.",
        ),
        panel(
            "Agent queue depth (queued executions)",
            [target('nexus_agent_executions{status="QUEUED"}', "queued")],
        ),
        panel(
            "Qdrant call latency p95",
            [
                target(
                    "histogram_quantile(0.95, sum by (operation, le) (rate(nexus_vector_store_duration_seconds_bucket[5m])))",
                    "{{operation}}",
                )
            ],
            unit="s",
        ),
        panel(
            "Kafka consumer lag",
            [target("sum by (topic, group) (nexus_kafka_consumer_lag)", "{{group}} {{topic}}")],
            description="Enterprise profile only.",
        ),
        panel(
            "Ingestion backlog",
            [
                target(
                    'sum(nexus_knowledge_document_versions{status=~"pending|processing"})',
                    "pending + processing",
                )
            ],
        ),
        panel(
            "Open dead letters",
            [target('sum(nexus_dead_letters{status="open"})', "open")],
            kind="stat",
        ),
    ],
)

AI = dashboard(
    "nexus-ai",
    "NexusAI · AI usage, agents, and tools",
    [
        panel(
            "Model calls by model and status",
            [
                target(
                    "sum by (model, status) (rate(nexus_llm_requests_total[5m]))",
                    "{{model}} {{status}}",
                )
            ],
            unit="reqps",
        ),
        panel(
            "Tokens per minute",
            [
                target(
                    "sum by (model, direction) (rate(nexus_llm_tokens_total[5m])) * 60",
                    "{{model}} {{direction}}",
                )
            ],
        ),
        panel(
            "Cost (USD, last hour)",
            [target("sum by (model) (increase(nexus_llm_cost_usd_total[1h]))", "{{model}}")],
            unit="currencyUSD",
        ),
        panel(
            "Model latency p95 and time to first token p95",
            [
                target(
                    "histogram_quantile(0.95, sum by (model, le) (rate(nexus_llm_request_duration_seconds_bucket[5m])))",
                    "{{model}} latency",
                ),
                target(
                    "histogram_quantile(0.95, sum by (model, le) (rate(nexus_llm_time_to_first_token_seconds_bucket[5m])))",
                    "{{model}} TTFT",
                ),
            ],
            unit="s",
        ),
        panel(
            "Model call success (measured) vs target",
            [
                target("nexus:sli_llm_success:ratio_rate1h", "measured (1h)"),
                target("nexus:slo_target:llm_success", "Target (configured)"),
            ],
            unit="percentunit",
        ),
        panel(
            "Retries and fallbacks",
            [
                target(
                    "sum by (model) (rate(nexus_llm_attempts_total[5m])) - sum by (model) (rate(nexus_llm_requests_total[5m]))",
                    "{{model}} retries",
                ),
                target(
                    "sum by (model) (rate(nexus_llm_fallbacks_total[5m]))", "{{model}} fallbacks"
                ),
            ],
        ),
        panel("Agent executions by status", [target("nexus_agent_executions", "{{status}}")]),
        panel(
            "Tool success rate",
            [
                target(
                    'sum by (tool) (nexus_agent_tool_invocations{status="completed"}) / clamp_min(sum by (tool) (nexus_agent_tool_invocations{status=~"completed|failed|denied"}), 1)',
                    "{{tool}}",
                )
            ],
            unit="percentunit",
        ),
        panel(
            "Tool duration (average)",
            [
                target(
                    "nexus_agent_tool_duration_seconds_sum / clamp_min(nexus_agent_tool_duration_seconds_count, 1)",
                    "{{tool}}",
                )
            ],
            unit="s",
        ),
        panel(
            "MCP tool calls by risk and status",
            [target("nexus_mcp_tool_invocations", "{{risk_category}} {{status}}")],
        ),
        panel(
            "Retrieval latency p95 by strategy",
            [
                target(
                    "histogram_quantile(0.95, sum by (strategy, le) (rate(nexus_retrieval_duration_seconds_bucket[5m])))",
                    "{{strategy}}",
                )
            ],
            unit="s",
        ),
        panel("Approvals by status", [target("nexus_approval_requests", "{{status}}")]),
    ],
)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for item in (PLATFORM, INFRASTRUCTURE, AI):
        (OUT / f"{item['uid']}.json").write_text(json.dumps(item, indent=2) + "\n")
        print("wrote", item["uid"])  # noqa: T201


if __name__ == "__main__":
    main()
