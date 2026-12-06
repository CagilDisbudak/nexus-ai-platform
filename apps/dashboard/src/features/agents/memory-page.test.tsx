import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MemoryPage } from "@/features/agents/memory-page";
import type { Memory } from "@/lib/api/agents";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const proposal: Memory = {
  id: "0193b7c2-0000-7000-8000-0000000000d1",
  workspace_id: WORKSPACE_ID,
  scope: "workspace",
  user_id: null,
  kind: "insight",
  content: "Refund questions should cite the refund policy v2.",
  status: "pending",
  source: "agent",
  source_execution_id: "0193b7c2-0000-7000-8000-0000000000e1",
  expires_at: null,
  created_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
  reviewed_by: null,
  reviewed_at: null,
  created_at: "2026-12-06T10:00:00Z",
};

function renderPage(permissions: string[], onPost?: (url: string, body: unknown) => Response) {
  const state = { memory: { ...proposal } };
  const posts: { url: string; body: unknown }[] = [];
  mockFetch((url, init) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: permissions });
    if (init.method === "POST") {
      const body = jsonBody(init);
      posts.push({ url, body });
      if (onPost) return onPost(url, body);
      if (url.endsWith("/review")) {
        state.memory = { ...state.memory, status: "approved" };
        return jsonResponse(state.memory);
      }
    }
    if (url.startsWith("/api/v1/agents/memory?")) {
      const status = new URL(url, "http://test").searchParams.get("status");
      const results = status && status !== state.memory.status ? [] : [state.memory];
      return jsonResponse({ count: results.length, results });
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<MemoryPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/memory",
    initialPath: "/o/acme/w/default/memory",
    permissions: [],
  });
  return posts;
}

describe("MemoryPage", () => {
  it("lets a reviewer approve an agent's proposal before it is used", async () => {
    const posts = renderPage(["memory:read", "memory:manage"]);
    const queue = await screen.findByRole("list", { name: "Memories awaiting review" });
    expect(within(queue).getByText(proposal.content)).toBeInTheDocument();
    expect(within(queue).getByRole("link", { name: "Proposed by an agent" })).toHaveAttribute(
      "href",
      `/o/acme/w/default/executions/${proposal.source_execution_id}`,
    );

    await userEvent.setup().click(within(queue).getByRole("button", { name: /^Approve/ }));
    await waitFor(() =>
      expect(posts).toEqual([
        { url: `/api/v1/agents/memory/${proposal.id}/review`, body: { decision: "approve" } },
      ]),
    );
    expect(await screen.findByText(/Nothing to review/)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: new RegExp(proposal.content) })).toHaveTextContent(
      "Approved",
    );
  });

  it("hides review and changes from readers", async () => {
    renderPage(["memory:read"]);
    expect(
      await screen.findByRole("row", { name: new RegExp(proposal.content) }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Memories awaiting review" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /add memory/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /delete memory/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /export/i })).toBeInTheDocument();
  });

  it("explains why a workspace memory with personal data is refused", async () => {
    const posts = renderPage(["memory:read", "memory:manage"], () =>
      problemResponse(400, {
        code: "personal_data",
        detail: "Workspace memories must not contain personal data (an email address).",
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /add memory/i }));
    const dialog = await screen.findByRole("dialog", { name: "Add memory" });
    await user.type(within(dialog).getByLabelText("Memory"), "Contact ada@example.com");
    await user.click(within(dialog).getByRole("button", { name: /save memory/i }));
    expect(
      await within(dialog).findByText(
        "Workspace memories must not contain personal data (an email address).",
      ),
    ).toBeInTheDocument();
    expect(posts[0]?.body).toEqual({
      workspace_id: WORKSPACE_ID,
      content: "Contact ada@example.com",
      kind: "knowledge",
      scope: "workspace",
      expires_at: null,
    });
  });

  it("explains a missing permission instead of failing", async () => {
    renderPage(["agent:read"]);
    expect(await screen.findByText("You can't view memory in this workspace")).toBeInTheDocument();
  });
});
