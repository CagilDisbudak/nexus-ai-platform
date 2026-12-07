"""Agent metrics measured from the `nexus_agents` database (OBS-002, ADR-0040).

Executions and tool calls run in Celery workers; their counts and durations come from the rows the workers write.
"""

from __future__ import annotations

from nexus_service.db_metrics import DatabaseMetrics, GaugeQuery, SummaryQuery, register

METRICS = register(
    DatabaseMetrics(
        [
            GaugeQuery(
                "nexus_agent_executions",
                "Agent executions by status (QUEUED is the agent queue depth).",
                ("status",),
                "SELECT status, count(*) FROM executions GROUP BY status",
            ),
            GaugeQuery(
                "nexus_agent_tool_invocations",
                "Tool invocations by tool and status (completed, failed, denied, started, waiting).",
                ("tool", "status"),
                "SELECT tool, status, count(*) FROM tool_invocations GROUP BY tool, status",
            ),
            SummaryQuery(
                "nexus_agent_tool_duration_seconds",
                "Duration of finished tool invocations (from start to completion, including approval waits).",
                ("tool",),
                "SELECT tool, count(*), coalesce(sum(extract(epoch FROM completed_at - started_at)), 0) "
                "FROM tool_invocations WHERE completed_at IS NOT NULL GROUP BY tool",
            ),
            SummaryQuery(
                "nexus_agent_execution_duration_seconds",
                "Duration of finished executions by status.",
                ("status",),
                "SELECT status, count(*), coalesce(sum(extract(epoch FROM completed_at - started_at)), 0) "
                "FROM executions WHERE completed_at IS NOT NULL AND started_at IS NOT NULL GROUP BY status",
            ),
            GaugeQuery(
                "nexus_agent_tokens_used",
                "Tokens used by agent executions by status (sum of the executions' recorded usage).",
                ("status",),
                "SELECT status, coalesce(sum(tokens_used), 0) FROM executions GROUP BY status",
            ),
        ]
    )
)
