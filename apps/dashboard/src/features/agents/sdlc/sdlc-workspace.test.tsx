import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ExecutionDetailPage } from "@/features/agents/execution-detail-page";
import type { ExecutionDetail, ExecutionReport } from "@/lib/api/agents";
import type { Sandbox, SandboxRun } from "@/lib/api/sandboxes";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch } from "@/test/utils";

// Monaco needs a real browser; the viewers are replaced by plain text here.
vi.mock("@/components/code/monaco-editors", () => ({
  CodeViewer: ({ content, label }: { content: string; label: string }) => (
    <pre aria-label={label}>{content}</pre>
  ),
  DiffViewer: ({
    original,
    modified,
    label,
  }: {
    original: string;
    modified: string;
    label: string;
  }) => (
    <div aria-label={label} data-testid="diff-viewer">
      <pre data-testid="diff-original">{original}</pre>
      <pre data-testid="diff-modified">{modified}</pre>
    </div>
  ),
}));

const ID = "0193b7c2-0000-7000-8000-0000000000e1";
const REPO = "0193b7c2-0000-7000-8000-0000000000c0";
const VERSION = "0193b7c2-0000-7000-8000-0000000000c1";
const SANDBOX = "0193b7c2-0000-7000-8000-0000000000b1";

const DIFF = [
  "diff --git a/accounts/views.py b/accounts/views.py",
  "--- a/accounts/views.py",
  "+++ b/accounts/views.py",
  "@@ -1,1 +1,2 @@",
  " import os",
  "+import json",
].join("\n");

function detail(overrides: Partial<ExecutionDetail> = {}): ExecutionDetail {
  return {
    id: ID,
    agent_id: "0193b7c2-0000-7000-8000-0000000000a1",
    agent_key: "sdlc",
    agent_version: 1,
    parent_execution_id: null,
    root_execution_id: ID,
    depth: 0,
    status: "FAILED",
    task: "Add a secure endpoint to update an account's daily transaction limit.",
    output: null,
    error_code: "no_eligible_model",
    error_message: "No model is available for this request.",
    iterations: 0,
    attempts: 1,
    tokens_used: 0,
    cost_usd: "0",
    token_budget: null,
    cost_budget_usd: null,
    deadline_at: "2026-12-06T11:00:00Z",
    requested_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
    created_at: "2026-12-06T10:00:00Z",
    started_at: "2026-12-06T10:00:01Z",
    completed_at: "2026-12-06T10:00:02Z",
    context: { repository_id: REPO },
    children: [],
    tool_invocations: [],
    artifacts: [],
    skills: [],
    granted_permissions: ["agent:execute", "model:invoke", "repository:read"],
    ...overrides,
  };
}

function report(): ExecutionReport {
  const {
    children: _children,
    tool_invocations: _calls,
    artifacts: _artifacts,
    skills: _skills,
    granted_permissions: _granted,
    ...execution
  } = detail();
  return {
    execution,
    duration_seconds: 0.8,
    model_calls: 0,
    tokens_used: 0,
    cost_usd: "0",
    agents: [
      {
        execution_id: ID,
        agent_key: "sdlc",
        depth: 0,
        status: "FAILED",
        iterations: 0,
        tokens_used: 0,
        cost_usd: "0",
        duration_seconds: 0.8,
      },
    ],
    tool_calls: [],
    approvals: [],
    tests: null,
    security: null,
    diff_stat: null,
    pull_requests: [],
    artifacts: [],
    audit_actions: { "agent.execution.created": 1, "agent.execution.failed": 1 },
  };
}

function sandbox(status: Sandbox["status"]): Sandbox {
  return {
    id: SANDBOX,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    repository_id: REPO,
    version_id: VERSION,
    execution_id: ID,
    status,
    image: "nexus/sandbox-python:local",
    limits: {},
    base_commit: "abcdef1234567890",
    error: null,
    created_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
    created_at: "2026-12-06T10:00:01Z",
    expires_at: "2026-12-06T10:30:01Z",
    destroyed_at: status === "destroyed" ? "2026-12-06T10:20:00Z" : null,
  };
}

function run(
  command: SandboxRun["command"],
  results: Record<string, unknown> | null,
  stdout = "",
): SandboxRun {
  return {
    id: `0193b7c2-0000-7000-8000-00000000${command.length.toString().padStart(4, "0")}`,
    sandbox_id: SANDBOX,
    command,
    args: {},
    exit_code: 0,
    timed_out: false,
    duration_ms: 1500,
    stdout,
    stderr: "",
    stdout_truncated: false,
    stderr_truncated: false,
    results,
    created_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
    created_at: "2026-12-06T10:10:00Z",
  };
}

const RUNS = [
  run("tests", {
    passed: 1,
    failed: 1,
    errors: 0,
    skipped: 0,
    total: 2,
    cases: [
      { classname: "tests.test_limit", name: "test_ok", status: "passed", time: 0.1, message: "" },
      {
        classname: "tests.test_limit",
        name: "test_negative",
        status: "failed",
        time: 0.1,
        message: "assert 200 == 400",
      },
    ],
  }),
  run("security_scan", {
    findings: [
      {
        test_id: "B105",
        test_name: "hardcoded_password_string",
        severity: "LOW",
        confidence: "MEDIUM",
        filename: "accounts/settings.py",
        line: 3,
        text: "Possible hardcoded password",
      },
    ],
    counts: { HIGH: 0, MEDIUM: 0, LOW: 1, UNDEFINED: 0 },
    total: 1,
  }),
  run("diff", { files_changed: 1, insertions: 1, deletions: 0, stat: " 1 file changed" }, DIFF),
];

function renderPage({
  sandboxes = [],
  runs = [],
  overrides = {},
}: {
  sandboxes?: Sandbox[];
  runs?: SandboxRun[];
  overrides?: Partial<ExecutionDetail>;
} = {}) {
  const calls: string[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({
        ...testWorkspace,
        my_permissions: ["agent:read", "agent:execute", "repository:read"],
      });
    if (url === `/api/v1/agents/executions/${ID}/stream`) return new Promise<Response>(() => {});
    if (url === `/api/v1/agents/executions/${ID}`) return jsonResponse(detail(overrides));
    if (url === `/api/v1/agents/executions/${ID}/report`) return jsonResponse(report());
    if (url === `/api/v1/knowledge/repositories/${REPO}`)
      return jsonResponse({ id: REPO, name: "banking-api" });
    if (url === `/api/v1/sandboxes?workspace_id=${WORKSPACE_ID}&execution_id=${ID}`)
      return jsonResponse(sandboxes);
    if (url === `/api/v1/sandboxes/${SANDBOX}/runs`) return jsonResponse(runs);
    if (url === `/api/v1/sandboxes/${SANDBOX}/tree`)
      return jsonResponse({
        entries: [
          { path: "accounts", type: "directory", size: 0 },
          { path: "accounts/views.py", type: "file", size: 20 },
        ],
        truncated: false,
      });
    if (url === `/api/v1/sandboxes/${SANDBOX}/diff`)
      return jsonResponse({
        base_commit: "abcdef1234567890",
        diff: DIFF,
        stat: " 1 file changed",
        truncated: false,
        files_changed: 1,
        insertions: 1,
        deletions: 0,
      });
    if (url === `/api/v1/sandboxes/${SANDBOX}/files?path=accounts%2Fviews.py`)
      return jsonResponse({
        path: "accounts/views.py",
        content: "import os\nimport json\n",
        size: 22,
        sha256: "ab".repeat(32),
      });
    if (
      url ===
      `/api/v1/knowledge/repositories/${REPO}/files?path=accounts%2Fviews.py&version_id=${VERSION}`
    )
      return jsonResponse({ path: "accounts/views.py", content: "import os\n", symbols: [] });
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<ExecutionDetailPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/executions/:executionId",
    initialPath: `/o/acme/w/default/executions/${ID}`,
    permissions: [],
  });
  return calls;
}

describe("SDLC workspace", () => {
  it("shows the stages and the report of a run that failed before any model call", async () => {
    renderPage();
    const panel = await screen.findByRole("region", { name: "SDLC workspace" });
    expect(within(panel).getByRole("tab", { name: /Stages/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(await within(panel).findByRole("link", { name: "banking-api" })).toHaveAttribute(
      "href",
      `/o/acme/w/default/repositories/${REPO}`,
    );
    const stages = within(panel).getAllByTestId("sdlc-stage");
    expect(stages).toHaveLength(12);
    expect(stages[0]).toHaveAttribute("data-state", "failed");
    expect(stages[0]).toHaveTextContent("Run ended: no_eligible_model");
    expect(stages.slice(1).every((stage) => stage.dataset.state === "not_started")).toBe(true);
    expect(within(panel).getByText(/no sandbox yet/)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(within(panel).getByRole("tab", { name: /Report/ }));
    expect(await within(panel).findByLabelText("Report totals")).toHaveTextContent("Model calls0");

    await user.click(within(panel).getByRole("tab", { name: /Files/ }));
    expect(within(panel).getByText("No sandbox yet")).toBeInTheDocument();
    await user.click(within(panel).getByRole("tab", { name: /Tests/ }));
    expect(within(panel).getByText("No test run yet")).toBeInTheDocument();
    await user.click(within(panel).getByRole("tab", { name: /Plan/ }));
    expect(within(panel).getByText("No plan submitted yet")).toBeInTheDocument();
  });

  it("keeps recorded runs and the diff visible after the sandbox was destroyed", async () => {
    const calls = renderPage({ sandboxes: [sandbox("destroyed")], runs: RUNS });
    const panel = await screen.findByRole("region", { name: "SDLC workspace" });
    expect(await within(panel).findByTestId("sandbox-status")).toHaveTextContent(
      "Sandbox destroyed",
    );
    const user = userEvent.setup();

    await user.click(within(panel).getByRole("tab", { name: /Tests/ }));
    const totals = await within(panel).findByRole("group", { name: "Test totals" });
    expect(totals).toHaveTextContent("Passed 1");
    expect(totals).toHaveTextContent("Failed 1");
    expect(within(panel).getByText("assert 200 == 400")).toBeInTheDocument();

    await user.click(within(panel).getByRole("tab", { name: /Security/ }));
    expect(within(panel).getByRole("group", { name: "Findings by severity" })).toHaveTextContent(
      "Low 1",
    );
    expect(within(panel).getByText("accounts/settings.py:3")).toBeInTheDocument();

    await user.click(within(panel).getByRole("tab", { name: /Diff/ }));
    expect(
      within(panel).getByText(/this is the diff recorded while it existed/),
    ).toBeInTheDocument();
    expect(within(panel).getByRole("list", { name: "Changed files" })).toHaveTextContent(
      "accounts/views.py",
    );
    expect(within(panel).getByLabelText("Changes to accounts/views.py")).toHaveTextContent(
      "+import json",
    );

    await user.click(within(panel).getByRole("tab", { name: /Files/ }));
    expect(within(panel).getByText("The sandbox is destroyed")).toBeInTheDocument();
    // A destroyed sandbox is never asked for live content.
    expect(calls.some((call) => call.endsWith("/tree") || call.endsWith("/diff"))).toBe(false);
  });

  it("shows live sandbox files and a side-by-side diff against the analyzed snapshot", async () => {
    renderPage({ sandboxes: [sandbox("ready")], runs: [] });
    const panel = await screen.findByRole("region", { name: "SDLC workspace" });
    const user = userEvent.setup();
    await waitFor(() =>
      expect(within(panel).getByTestId("sandbox-status")).toHaveTextContent("Sandbox ready"),
    );

    await user.click(within(panel).getByRole("tab", { name: /Files/ }));
    const tree = await within(panel).findByRole("navigation", { name: "Sandbox files" });
    await user.click(await within(tree).findByRole("button", { name: /views\.py/ }));
    expect(
      await within(panel).findByLabelText("Sandbox contents of accounts/views.py"),
    ).toHaveTextContent("import json");

    await user.click(within(panel).getByRole("tab", { name: /Diff/ }));
    expect(await within(panel).findByTestId("diff-stat")).toHaveTextContent("1 files changed");
    expect(await within(panel).findByTestId("diff-original")).toHaveTextContent("import os");
    expect(within(panel).getByTestId("diff-modified")).toHaveTextContent("import json");
    await user.click(within(panel).getByRole("radio", { name: "Unified" }));
    expect(within(panel).getByLabelText("Changes to accounts/views.py")).toHaveTextContent(
      "+import json",
    );
  });

  it("is not shown for executions without a repository", async () => {
    const calls = renderPage({ overrides: { context: {} } });
    expect(await screen.findByTestId("execution-error")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "SDLC workspace" })).not.toBeInTheDocument();
    expect(calls.some((call) => call.includes("/sandboxes"))).toBe(false);
  });
});
