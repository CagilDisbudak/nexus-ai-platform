import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SecurityFindingsView, TestResultsView } from "@/features/agents/sdlc/result-views";
import { asSecurityResults, asTestResults, pickSandbox } from "@/features/agents/sdlc/results";

const JUNIT = {
  passed: 2,
  failed: 1,
  errors: 1,
  skipped: 1,
  total: 5,
  duration: 1.234,
  cases: [
    {
      classname: "tests.test_accounts",
      name: "test_list",
      status: "passed",
      time: 0.01,
      message: "",
    },
    {
      classname: "tests.test_limit",
      name: "test_rejects_negative_limit",
      status: "failed",
      time: 0.02,
      message: "AssertionError: assert 200 == 400",
    },
    {
      classname: "tests.test_limit",
      name: "test_owner_only",
      status: "passed",
      time: 0.03,
      message: "",
    },
    {
      classname: "tests.test_limit",
      name: "test_db",
      status: "error",
      time: 0,
      message: "OperationalError",
    },
    {
      classname: "tests.test_slow",
      name: "test_skip",
      status: "skipped",
      time: 0,
      message: "slow",
    },
  ],
  cases_truncated: false,
};

const BANDIT = {
  findings: [
    {
      test_id: "B105",
      test_name: "hardcoded_password_string",
      severity: "LOW",
      confidence: "MEDIUM",
      filename: "accounts/settings.py",
      line: 12,
      text: "Possible hardcoded password: 'secret'",
    },
    {
      test_id: "B608",
      test_name: "hardcoded_sql_expressions",
      severity: "MEDIUM",
      confidence: "LOW",
      filename: "transactions/queries.py",
      line: 40,
      text: "Possible SQL injection vector through string-based query construction.",
    },
  ],
  counts: { HIGH: 0, MEDIUM: 1, LOW: 1, UNDEFINED: 0 },
  total: 2,
  errors: [],
  findings_truncated: false,
};

describe("TestResultsView", () => {
  it("shows totals and the test cases with their messages, failures first", async () => {
    const results = asTestResults(JUNIT);
    expect(results).not.toBeNull();
    render(<TestResultsView results={results!} />);
    const totals = screen.getByRole("group", { name: "Test totals" });
    expect(totals).toHaveTextContent("Passed 2");
    expect(totals).toHaveTextContent("Failed 1");
    expect(totals).toHaveTextContent("Errors 1");
    expect(totals).toHaveTextContent("Skipped 1");
    expect(totals).toHaveTextContent("5 total · 1.23 s");

    const table = screen.getByRole("table", { name: "Test cases" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(5);
    // Failures and errors come first.
    expect(rows[0]).toHaveTextContent("error");
    expect(rows[0]).toHaveTextContent("tests.test_limit::test_db");
    expect(rows[0]).toHaveTextContent("OperationalError");
    expect(rows[1]).toHaveTextContent("failed");
    expect(rows[1]).toHaveTextContent("tests.test_limit::test_rejects_negative_limit");
    expect(rows[1]).toHaveTextContent("AssertionError: assert 200 == 400");

    await userEvent.setup().click(screen.getByRole("checkbox", { name: "Failures only" }));
    expect(within(table).getAllByRole("row").slice(1)).toHaveLength(2);
  });

  it("says when the report lists no cases or was truncated", () => {
    render(
      <TestResultsView results={asTestResults({ ...JUNIT, cases: [], cases_truncated: true })!} />,
    );
    expect(screen.getByText("The report lists no test cases.")).toBeInTheDocument();
    expect(screen.getByText(/Only the first 0 of 5 cases were recorded/)).toBeInTheDocument();
  });

  it("ignores values that are not a JUnit summary", () => {
    expect(asTestResults(null)).toBeNull();
    expect(asTestResults({ error: "The JUnit report could not be parsed." })).toBeNull();
  });
});

describe("SecurityFindingsView", () => {
  it("shows counts by severity and the findings, most severe first", () => {
    render(<SecurityFindingsView results={asSecurityResults(BANDIT)!} />);
    const counts = screen.getByRole("group", { name: "Findings by severity" });
    expect(counts).toHaveTextContent("High 0");
    expect(counts).toHaveTextContent("Medium 1");
    expect(counts).toHaveTextContent("Low 1");
    expect(counts).toHaveTextContent("2 findings");

    const rows = within(screen.getByRole("table", { name: "Security findings" }))
      .getAllByRole("row")
      .slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("MEDIUM");
    expect(rows[0]).toHaveTextContent("LOW");
    expect(rows[0]).toHaveTextContent("B608");
    expect(rows[0]).toHaveTextContent("transactions/queries.py:40");
    expect(rows[0]).toHaveTextContent("Possible SQL injection vector");
    expect(rows[1]).toHaveTextContent("B105");
    expect(rows[1]).toHaveTextContent("accounts/settings.py:12");
  });

  it("reports a clean scan", () => {
    render(
      <SecurityFindingsView
        results={asSecurityResults({
          findings: [],
          counts: { HIGH: 0, MEDIUM: 0, LOW: 0 },
          total: 0,
        })!}
      />,
    );
    expect(screen.getByText("Bandit reported no findings.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("counts findings when the report has no counts", () => {
    const results = asSecurityResults({ findings: BANDIT.findings });
    expect(results?.counts).toEqual({ LOW: 1, MEDIUM: 1 });
    expect(results?.total).toBe(2);
  });
});

describe("pickSandbox", () => {
  it("prefers a live sandbox, then the newest one", () => {
    const old = { id: "a", status: "ready", created_at: "2026-12-06T10:00:00Z" };
    const newer = { id: "b", status: "destroyed", created_at: "2026-12-06T11:00:00Z" };
    expect(pickSandbox([newer, old])?.id).toBe("a");
    expect(pickSandbox([{ ...old, status: "expired" }, newer])?.id).toBe("b");
    expect(pickSandbox([])).toBeNull();
  });
});
