import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { OverviewPage } from "@/features/overview/overview-page";
import { useAuthStore } from "@/lib/auth/store";
import { usePreferencesStore } from "@/lib/preferences";
import { ORG_ID, renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch, problemResponse, testUser, urlOf } from "@/test/utils";

const health = {
  status: "up",
  version: "0.11.0",
  checked_at: new Date().toISOString(),
  components: { database: { status: "up", latency_ms: 4 }, cache: { status: "up", latency_ms: 1 } },
};

function bucket(key: string, requests: number, errors = 0) {
  return {
    key,
    requests,
    errors,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd: "0.10",
    estimated_cost_usd: "0",
    avg_latency_ms: 420,
  };
}

function renderOverview({
  permissions,
  workspacePermissions = [],
  healthResponse = () => jsonResponse(health),
}: {
  permissions: string[];
  workspacePermissions?: string[];
  healthResponse?: () => Response;
}) {
  const fetch = mockFetch((url) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: workspacePermissions });
    if (url === "/api/v1/system/health") return healthResponse();
    if (url.startsWith("/api/v1/agents/executions?")) {
      const params = new URL(url, "http://test").searchParams;
      if (params.get("status") === "RUNNING") return jsonResponse({ count: 2, results: [] });
      return jsonResponse({ count: 14, results: [] });
    }
    if (url.startsWith(`/api/v1/organizations/${ORG_ID}/approvals?`))
      return jsonResponse({ count: 1, next: null, previous: null, results: [] });
    if (url.startsWith(`/api/v1/organizations/${ORG_ID}/llm-usage/summary?`))
      return jsonResponse({
        since: new Date(Date.now() - 6 * 86_400_000).toISOString(),
        totals: { ...bucket("total", 1234, 3), cost_usd: "4.20" },
        by_model: [],
        by_day: [],
      });
    if (url.startsWith(`/api/v1/organizations/${ORG_ID}/api-keys`))
      return jsonResponse({ count: 0, next: null, previous: null, results: [] });
    return jsonResponse({ detail: "not found" }, 404);
  });
  renderOrgRoute(<OverviewPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/overview",
    initialPath: "/o/acme/w/default/overview",
    permissions,
  });
  return fetch;
}

beforeEach(() => {
  useAuthStore.setState({ user: testUser });
  usePreferencesStore.setState({ locale: "en", motion: false });
});

afterEach(() => {
  usePreferencesStore.setState({ motion: true });
});

describe("OverviewPage", () => {
  it("greets the user and summarizes the real state of the workspace", async () => {
    renderOverview({
      permissions: ["approval:read", "usage:read"],
      workspacePermissions: ["agent:read"],
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/, Ada\.$/);
    expect(
      await screen.findByText(
        "Everything is running normally. 2 agent runs are in progress. One decision is waiting on you.",
      ),
    ).toBeVisible();
  });

  it("shows figures from the APIs in the KPIs and the platform flow", async () => {
    renderOverview({
      permissions: ["approval:read", "usage:read"],
      workspacePermissions: ["agent:read"],
    });
    const flow = screen.getByRole("group", { name: "Live platform flow" });
    expect(
      await within(flow).findByRole("button", { name: /Agent engine.*2 running/ }),
    ).toBeVisible();
    expect(
      await within(flow).findByRole("button", { name: /LLM gateway.*1.2K requests/ }),
    ).toBeVisible();
    expect(within(flow).getByRole("button", { name: /People.*1 waiting/ })).toBeVisible();
    expect(await screen.findByText("14 runs in this workspace")).toBeVisible();
    expect(screen.getByText("3 failed")).toBeVisible();
    expect(screen.getByText("$4.20")).toBeVisible();
  });

  it("does not request data the caller cannot read", async () => {
    const fetch = renderOverview({ permissions: [] });
    expect(await screen.findByText("Usage is restricted")).toBeVisible();
    expect(screen.getByText("Executions are restricted")).toBeVisible();
    expect(screen.getByText("Approvals are restricted")).toBeVisible();
    const flow = screen.getByRole("group", { name: "Live platform flow" });
    expect(within(flow).getByRole("button", { name: /Agent engine.*No access/ })).toBeVisible();
    const urls = fetch.mock.calls.map(([input]) => urlOf(input));
    expect(urls.some((url) => url.includes("/llm-usage"))).toBe(false);
    expect(urls.some((url) => url.includes("/agents/executions"))).toBe(false);
    expect(urls.some((url) => url.includes("/approvals"))).toBe(false);
  });

  it("says so when the control plane cannot be reached", async () => {
    renderOverview({
      permissions: [],
      healthResponse: () => problemResponse(503, { code: "unavailable", title: "Unavailable" }),
    });
    expect(await screen.findByText("The control plane cannot be reached.")).toBeVisible();
  });
});
