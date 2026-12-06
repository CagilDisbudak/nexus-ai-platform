import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ExecutionsPage } from "@/features/agents/executions-page";
import type { ExecutionStatus, ExecutionSummary } from "@/lib/api/agents";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch, problemResponse } from "@/test/utils";

function execution(index: number, status: ExecutionStatus): ExecutionSummary {
  const id = `0193b7c2-0000-7000-8000-${String(index).padStart(12, "0")}`;
  return {
    id,
    agent_id: "0193b7c2-0000-7000-8000-0000000000a1",
    agent_key: "research",
    agent_version: 2,
    parent_execution_id: null,
    root_execution_id: id,
    depth: 0,
    status,
    task: `Task number ${index}`,
    output: null,
    error_code: status === "FAILED" ? "no_eligible_model" : null,
    error_message: null,
    iterations: 1,
    attempts: 1,
    tokens_used: 1200,
    cost_usd: "0.0042",
    token_budget: null,
    cost_budget_usd: null,
    deadline_at: "2026-12-06T10:05:00Z",
    requested_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
    created_at: "2026-12-06T10:00:00Z",
    started_at: "2026-12-06T10:00:01Z",
    completed_at: "2026-12-06T10:00:09Z",
  };
}

function renderPage(list: (params: URLSearchParams) => Response | Promise<Response>) {
  const requests: URLSearchParams[] = [];
  mockFetch((url) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: ["agent:read"] });
    if (url.startsWith("/api/v1/agents/executions?")) {
      const params = new URL(url, "http://test").searchParams;
      requests.push(params);
      return list(params);
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<ExecutionsPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/executions",
    initialPath: "/o/acme/w/default/executions",
    permissions: [],
  });
  return requests;
}

describe("ExecutionsPage", () => {
  it("loads runs with status, usage, links, and pages through them", async () => {
    let release: () => void = () => {};
    const all = Array.from({ length: 30 }, (_, index) =>
      execution(index + 1, index === 0 ? "FAILED" : "COMPLETED"),
    );
    const requests = renderPage((params) => {
      const offset = Number(params.get("offset") ?? 0);
      const response = jsonResponse({ count: all.length, results: all.slice(offset, offset + 25) });
      if (offset > 0) return response;
      return new Promise<Response>((resolve) => (release = () => resolve(response)));
    });
    // The table shows its loading state while the list request is in flight.
    await waitFor(() => expect(requests).toHaveLength(1));
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Executions" })).toBeInTheDocument();
    release();

    const first = await screen.findByRole("row", { name: /Task number 1\b/ });
    expect(within(first).getByTestId("execution-status")).toHaveTextContent("Failed");
    expect(within(first).getByText("no_eligible_model")).toBeInTheDocument();
    expect(within(first).getByText("1,200")).toBeInTheDocument();
    expect(within(first).getByRole("link", { name: "Task number 1" })).toHaveAttribute(
      "href",
      `/o/acme/w/default/executions/${all[0]?.id}`,
    );
    expect(requests[0]?.get("workspace_id")).toBe(WORKSPACE_ID);
    expect(requests[0]?.get("limit")).toBe("25");
    expect(screen.getByText("1–25 of 30")).toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByRole("row", { name: /Task number 30/ })).toBeInTheDocument();
    expect(requests.at(-1)?.get("offset")).toBe("25");
  });

  it("explains an empty list and an empty filter result", async () => {
    const requests = renderPage(() => jsonResponse({ count: 0, results: [] }));
    expect(await screen.findByText("No executions yet")).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await user.click(await screen.findByRole("option", { name: "Paused" }));
    expect(await screen.findByText("No executions match")).toBeInTheDocument();
    expect(requests.at(-1)?.get("status")).toBe("PAUSED");
  });

  it("shows errors with a retry", async () => {
    let attempts = 0;
    renderPage(() => {
      attempts += 1;
      return attempts === 1
        ? problemResponse(500, { code: "internal_error", title: "Server error" })
        : jsonResponse({ count: 1, results: [execution(1, "RUNNING")] });
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Server error");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    const row = await screen.findByRole("row", { name: /Task number 1/ });
    expect(within(row).getByTestId("execution-status")).toHaveTextContent("Running");
  });
});
