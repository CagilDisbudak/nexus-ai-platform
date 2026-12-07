"""MCP hub metrics measured from `nexus_integrations` (OBS-002, ADR-0040): tool calls by risk and outcome."""

from __future__ import annotations

from nexus_service.db_metrics import DatabaseMetrics, GaugeQuery, SummaryQuery, register

METRICS = register(
    DatabaseMetrics(
        [
            GaugeQuery(
                "nexus_mcp_tool_invocations",
                "MCP tool calls by risk category and status.",
                ("risk_category", "status"),
                "SELECT risk_category, status, count(*) FROM tool_invocations GROUP BY risk_category, status",
            ),
            SummaryQuery(
                "nexus_mcp_tool_duration_seconds",
                "Duration of MCP tool calls by risk category.",
                ("risk_category",),
                "SELECT risk_category, count(*), coalesce(sum(duration_ms), 0) / 1000.0 "
                "FROM tool_invocations GROUP BY risk_category",
            ),
            GaugeQuery(
                "nexus_mcp_servers",
                "Registered MCP servers by health status.",
                ("status",),
                "SELECT status, count(*) FROM mcp_servers GROUP BY status",
            ),
        ]
    )
)
