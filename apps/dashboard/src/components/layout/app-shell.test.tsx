import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { AppShell } from "@/components/layout/app-shell";
import { OrgContext } from "@/features/organizations/org-context";
import { useAuthStore } from "@/lib/auth/store";
import { usePreferencesStore } from "@/lib/preferences";
import { useUiStore } from "@/lib/ui-store";
import { ORG_ID, orgContextValue, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, LocationProbe, mockFetch, renderRoutes, testUser } from "@/test/utils";

function renderShell(initialPath = "/o/acme/w/default/overview") {
  mockFetch((url) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: ["agent:read", "memory:read"] });
    if (url === "/api/v1/system/health")
      return jsonResponse({
        status: "up",
        version: "0.11.0",
        checked_at: new Date().toISOString(),
        components: { database: { status: "up", latency_ms: 3 } },
      });
    if (url.startsWith(`/api/v1/organizations/${ORG_ID}/approvals?`))
      return jsonResponse({ count: 2, next: null, previous: null, results: [] });
    return jsonResponse({ detail: "not found" }, 404);
  });
  const value = orgContextValue(["approval:read", "audit:read", "model:read", "usage:read"]);
  const page = (name: string) => (
    <>
      <p>{name} page</p>
      <LocationProbe />
    </>
  );
  return renderRoutes(
    [
      {
        path: "/o/:orgSlug",
        element: (
          <OrgContext.Provider value={value}>
            <AppShell />
          </OrgContext.Provider>
        ),
        children: [
          { path: "w/:workspaceSlug/overview", element: page("Overview") },
          { path: "w/:workspaceSlug/agents", element: page("Agents") },
          { path: "w/:workspaceSlug/skills", element: page("Skills") },
          { path: "model-providers", element: page("Model providers") },
        ],
      },
    ],
    initialPath,
  );
}

beforeEach(() => {
  useAuthStore.setState({ user: testUser });
  usePreferencesStore.setState({ locale: "en", motion: false });
});

afterEach(() => {
  useUiStore.setState({ paletteOpen: false, sidebarCollapsed: false });
  usePreferencesStore.setState({ locale: "en", motion: true });
});

describe("AppShell", () => {
  it("lists permitted areas in the rail and the active area's items in the sub-navigation", async () => {
    renderShell();
    const rail = screen.getByRole("navigation", { name: "Areas" });
    await waitFor(() => expect(within(rail).getByRole("link", { name: "Agents" })).toBeVisible());
    expect(
      within(rail)
        .getAllByRole("link")
        .map((link) => link.getAttribute("aria-label")),
    ).toEqual(["Workspace", "Agents", "Models", "Governance", "Settings"]);
    const main = screen.getByRole("navigation", { name: "Main" });
    expect(
      within(main)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Overview", "Workspaces", "Team members"]);
  });

  it("switches the sub-navigation when a rail area is chosen", async () => {
    const user = userEvent.setup();
    renderShell();
    const rail = screen.getByRole("navigation", { name: "Areas" });
    await user.click(await within(rail).findByRole("link", { name: "Agents" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/o/acme/w/default/agents");
    const main = screen.getByRole("navigation", { name: "Main" });
    expect(within(main).getByRole("link", { name: "Memory" })).toBeVisible();
    await user.click(within(main).getByRole("link", { name: "Skills" }));
    expect(screen.getByText("Skills page")).toBeVisible();
  });

  it("shows live health and pending approvals in the top bar", async () => {
    renderShell();
    expect(await screen.findByRole("link", { name: "Pending approvals: 2" })).toBeVisible();
    expect(await screen.findByText("All systems normal")).toBeInTheDocument();
    expect(screen.getByText("nexus v0.11.0")).toBeInTheDocument();
  });

  it("opens the command palette with Ctrl+K and jumps to a page", async () => {
    const user = userEvent.setup();
    renderShell();
    await screen.findByRole("link", { name: "Pending approvals: 2" });
    await user.keyboard("{Control>}k{/Control}");
    const input = await screen.findByRole("combobox", { name: "Search" });
    await user.type(input, "model prov");
    expect(screen.getByRole("option", { name: /Model providers/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Model providers page")).toBeVisible();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("switches the interface to Turkish", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.click(screen.getByRole("radio", { name: "TR" }));
    const rail = screen.getByRole("navigation", { name: "Areas" });
    expect(await within(rail).findByRole("link", { name: "Ajanlar" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Genel bakış" })).toBeVisible();
    expect(screen.getByText("Tüm sistemler normal")).toBeInTheDocument();
  });
});
