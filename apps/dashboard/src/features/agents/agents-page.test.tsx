import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AgentsPage } from "@/features/agents/agents-page";
import type { Agent } from "@/lib/api/agents";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const LIST_URL = `/api/v1/agents?workspace_id=${WORKSPACE_ID}`;

function agent(key: string, name: string, overrides: Partial<Agent> = {}): Agent {
  return {
    id: `0193b7c2-0000-7000-8000-0000000000${key === "research" ? "a1" : "a2"}`,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    key,
    name,
    description: "",
    current_version: {
      id: "0193b7c2-0000-7000-8000-0000000000c1",
      agent_id: "0193b7c2-0000-7000-8000-0000000000a1",
      version: 1,
      config: { system_prompt: "Help.", tools: ["knowledge_search"] },
      notes: "",
      created_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
      created_at: "2026-12-06T10:00:00Z",
    },
    effective_tools: { tools: ["knowledge_search"], requested_by_skills_but_not_granted: [] },
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
    ...overrides,
  };
}

function renderPage(
  permissions: string[],
  list: () => Response | Promise<Response>,
  onPost?: (url: string) => Response,
) {
  const calls: string[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: permissions });
    if (init.method === "POST" && onPost) return onPost(url);
    if (url === LIST_URL) return list();
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<AgentsPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/agents",
    initialPath: "/o/acme/w/default/agents",
    permissions: [],
  });
  return calls;
}

describe("AgentsPage", () => {
  it("shows a loading state, then the agents with their tools and skill warnings", async () => {
    let release: (response: Response) => void = () => {};
    const calls = renderPage(
      ["agent:read", "agent:configure", "agent:execute"],
      () => new Promise<Response>((resolve) => (release = resolve)),
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Agents" })).toBeInTheDocument();
    // The list request is in flight: the grid shows its loading state.
    await waitFor(() => expect(calls).toContain(`GET ${LIST_URL}`));
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();

    release(
      jsonResponse([
        agent("research", "Research", {
          effective_tools: {
            tools: ["knowledge_search"],
            requested_by_skills_but_not_granted: ["create_report"],
          },
        }),
      ]),
    );
    const link = await screen.findByRole("link", { name: "Research" });
    expect(link).toHaveAttribute(
      "href",
      "/o/acme/w/default/agents/0193b7c2-0000-7000-8000-0000000000a1",
    );
    expect(screen.queryByRole("status", { name: "Loading" })).not.toBeInTheDocument();
    expect(screen.getByText("Knowledge search")).toBeInTheDocument();
    expect(screen.getByText(/Skills cannot grant tools/)).toHaveTextContent("Create report");
    expect(screen.getByRole("button", { name: "Run Research" })).toBeInTheDocument();
  });

  it("offers the default agents when the workspace has none", async () => {
    let installed = false;
    const calls = renderPage(
      ["agent:read", "agent:configure"],
      () =>
        jsonResponse(
          installed ? [agent("research", "Research"), agent("supervisor", "Supervisor")] : [],
        ),
      (url) => {
        installed = true;
        return url === `/api/v1/agents/defaults?workspace_id=${WORKSPACE_ID}`
          ? jsonResponse([agent("research", "Research"), agent("supervisor", "Supervisor")])
          : jsonResponse({ detail: "unexpected" }, 404);
      },
    );
    expect(await screen.findByText("No agents yet")).toBeInTheDocument();
    await userEvent
      .setup()
      .click(screen.getAllByRole("button", { name: "Install default agents" })[0] as HTMLElement);
    expect(await screen.findByRole("link", { name: "Supervisor" })).toBeInTheDocument();
    expect(calls).toContain(`POST /api/v1/agents/defaults?workspace_id=${WORKSPACE_ID}`);
    // Without agent:execute there is nothing to run.
    expect(screen.queryByRole("button", { name: /^Run / })).not.toBeInTheDocument();
  });

  it("shows errors with a retry", async () => {
    let attempts = 0;
    renderPage(["agent:read"], () => {
      attempts += 1;
      return attempts === 1
        ? problemResponse(503, { code: "unavailable", title: "Service unavailable" })
        : jsonResponse([agent("research", "Research")]);
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Service unavailable");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Research" })).toBeInTheDocument();
  });

  it("is read-only for viewers and explains a missing permission", async () => {
    renderPage(["agent:read"], () => jsonResponse([]));
    expect(await screen.findByText("No agents yet")).toBeInTheDocument();
    expect(screen.getByText(/once someone with agent:configure/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create agent" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Install default agents" }),
    ).not.toBeInTheDocument();
  });

  it("explains when agents cannot be viewed in the workspace", async () => {
    const calls = renderPage(["memory:read"], () => jsonResponse([]));
    expect(await screen.findByText("You can't view agents in this workspace")).toBeInTheDocument();
    await waitFor(() => expect(calls).not.toContain(`GET ${LIST_URL}`));
  });
});
