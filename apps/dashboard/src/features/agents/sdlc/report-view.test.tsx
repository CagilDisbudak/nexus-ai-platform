import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ReportView } from "@/features/agents/sdlc/report-view";
import type { ExecutionReport, ExecutionSummary } from "@/lib/api/agents";
import { renderRoutes } from "@/test/utils";

const ROOT = "0193b7c2-0000-7000-8000-0000000000e1";
const CHILD = "0193b7c2-0000-7000-8000-0000000000e2";
const APPROVAL = "0193b7c2-0000-7000-8000-0000000000a9";

const summary: ExecutionSummary = {
  id: ROOT,
  agent_id: "0193b7c2-0000-7000-8000-0000000000a1",
  agent_key: "sdlc",
  agent_version: 1,
  parent_execution_id: null,
  root_execution_id: ROOT,
  depth: 0,
  status: "COMPLETED",
  task: "Add a daily limit endpoint",
  output: "Done",
  error_code: null,
  error_message: null,
  iterations: 9,
  attempts: 2,
  tokens_used: 48210,
  cost_usd: "0.4321",
  token_budget: null,
  cost_budget_usd: null,
  deadline_at: "2026-12-06T11:00:00Z",
  requested_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
  created_at: "2026-12-06T10:00:00Z",
  started_at: "2026-12-06T10:00:01Z",
  completed_at: "2026-12-06T10:12:31Z",
  context: { repository_id: "0193b7c2-0000-7000-8000-0000000000c0" },
};

function report(overrides: Partial<ExecutionReport> = {}): ExecutionReport {
  return {
    execution: summary,
    duration_seconds: 750.4,
    model_calls: 31,
    tokens_used: 48210,
    cost_usd: "0.4321",
    agents: [
      {
        execution_id: ROOT,
        agent_key: "sdlc",
        depth: 0,
        status: "COMPLETED",
        iterations: 9,
        tokens_used: 20000,
        cost_usd: "0.2",
        duration_seconds: 750.4,
      },
      {
        execution_id: CHILD,
        agent_key: "developer",
        depth: 1,
        status: "COMPLETED",
        iterations: 6,
        tokens_used: 28210,
        cost_usd: "0.2321",
        duration_seconds: 42.5,
      },
    ],
    tool_calls: [
      {
        tool: "sandbox_run_tests",
        total: 2,
        completed: 2,
        failed: 0,
        denied: 0,
        waiting_approval: 0,
      },
      {
        tool: "mcp__desk__create_pull_request",
        total: 1,
        completed: 1,
        failed: 0,
        denied: 0,
        waiting_approval: 0,
      },
    ],
    approvals: [
      { approval_id: APPROVAL, tool: "request_approval", status: "completed" },
      {
        approval_id: "0193b7c2-0000-7000-8000-0000000000aa",
        tool: "mcp__desk__create_pull_request",
        status: "completed",
      },
    ],
    tests: { passed: 55, failed: 0, errors: 0, skipped: 1, total: 56, cases: [] },
    security: { findings: [], counts: { HIGH: 0, MEDIUM: 0, LOW: 2, UNDEFINED: 0 }, total: 2 },
    diff_stat: " accounts/views.py | 24 ++++++\n 1 file changed, 24 insertions(+)",
    pull_requests: [
      {
        number: 3,
        title: "Add daily limit update endpoint",
        branch: "nexus/daily-limit-update",
        base: "main",
        url: "demo://code-hosting/banking-api/pulls/3",
      },
    ],
    artifacts: [
      {
        id: "0193b7c2-0000-7000-8000-0000000000f9",
        execution_id: ROOT,
        kind: "report",
        title: "DEMO-001 report",
        content: "# Report",
        created_at: "2026-12-06T10:12:30Z",
      },
    ],
    audit_actions: { "agent.execution.created": 9, "agent.tool.invoked": 41 },
    ...overrides,
  };
}

function renderReport(value: ExecutionReport) {
  return renderRoutes(
    [
      {
        path: "/",
        element: (
          <ReportView
            report={value}
            executionHref={(id) => `/executions/${id}`}
            approvalHref={(id) => `/approvals/${id}`}
          />
        ),
      },
    ],
    "/",
  );
}

describe("ReportView", () => {
  it("shows the factual report of an execution tree", async () => {
    renderReport(report());
    const kpis = await screen.findByLabelText("Report totals");
    expect(kpis).toHaveTextContent("Duration12 min 30 s");
    expect(kpis).toHaveTextContent("Model calls31");
    expect(kpis).toHaveTextContent("Tokens48,210");
    expect(kpis).toHaveTextContent("Cost$0.43");

    const agents = screen.getByRole("table", { name: "Agents" });
    expect(within(agents).getByRole("link", { name: "developer" })).toHaveAttribute(
      "href",
      `/executions/${CHILD}`,
    );
    expect(within(agents).getAllByRole("row")).toHaveLength(3);

    const tools = screen.getByRole("table", { name: "Tool calls" });
    expect(within(tools).getByText("Sandbox: run tests")).toBeInTheDocument();
    expect(within(tools).getByText("mcp__desk__create_pull_request")).toBeInTheDocument();

    const approvals = screen.getByRole("list", { name: "Approvals" });
    expect(within(approvals).getAllByRole("link")[0]).toHaveAttribute(
      "href",
      `/approvals/${APPROVAL}`,
    );

    expect(screen.getByLabelText("Test summary")).toHaveTextContent("Passed55");
    expect(screen.getByLabelText("Security summary")).toHaveTextContent("LOW2");
    expect(screen.getByText(/1 file changed, 24 insertions/)).toBeInTheDocument();

    const pulls = screen.getByRole("list", { name: "Pull requests" });
    expect(pulls).toHaveTextContent("#3");
    expect(pulls).toHaveTextContent("nexus/daily-limit-update");
    // A non-web URL (the demo code host) is shown as text, never as a link.
    expect(within(pulls).queryByRole("link")).not.toBeInTheDocument();
    expect(pulls).toHaveTextContent("demo://code-hosting/banking-api/pulls/3");

    expect(screen.getByRole("list", { name: "Report artifacts" })).toHaveTextContent(
      "DEMO-001 report",
    );
    const audit = screen.getByRole("table", { name: "Audit actions" });
    expect(audit).toHaveTextContent("agent.tool.invoked41");
  });

  it("renders a run that failed before any model call", async () => {
    renderReport(
      report({
        duration_seconds: 0.4,
        model_calls: 0,
        tokens_used: 0,
        cost_usd: "0",
        agents: [{ ...report().agents[0]!, status: "FAILED", iterations: 0, tokens_used: 0 }],
        tool_calls: [],
        approvals: [],
        tests: null,
        security: null,
        diff_stat: null,
        pull_requests: [],
        artifacts: [],
        audit_actions: {},
      }),
    );
    expect(await screen.findByLabelText("Report totals")).toHaveTextContent("Model calls0");
    expect(screen.getByText("No tool was called.")).toBeInTheDocument();
    expect(screen.getByText("No approval was requested.")).toBeInTheDocument();
    expect(screen.getByText("No test run was recorded.")).toBeInTheDocument();
    expect(screen.getByText("No security scan was recorded.")).toBeInTheDocument();
    expect(screen.getByText("No pull request was opened.")).toBeInTheDocument();
    expect(screen.getByText("No audit event was recorded.")).toBeInTheDocument();
  });
});
