import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { InvitationPage } from "@/features/invitations/invitation-page";
import type { InvitationPreview } from "@/lib/api/invitations";
import { useAuthStore } from "@/lib/auth/store";
import {
  LocationProbe,
  jsonResponse,
  mockFetch,
  problemResponse,
  renderRoutes,
  testUser,
} from "@/test/utils";

const TOKEN = "nxi_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQ";

const preview: InvitationPreview = {
  organization_name: "Acme",
  email_masked: "a***@example.com",
  expires_at: "2099-12-13T10:00:00Z",
  status: "valid",
};

function renderPage({
  invitation = preview,
  accept,
}: {
  invitation?: InvitationPreview | Response;
  accept?: () => Response;
} = {}) {
  const calls: string[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/invitations/${TOKEN}`)
      return invitation instanceof Response ? invitation : jsonResponse(invitation);
    if (url === `/api/v1/invitations/${TOKEN}/accept` && init.method === "POST")
      return accept ? accept() : jsonResponse({}, 500);
    if (url === "/api/v1/auth/logout") return jsonResponse(null, 204);
    return jsonResponse([]);
  });
  renderRoutes(
    [
      { path: "invitations/:token", element: <InvitationPage /> },
      { path: "*", element: <LocationProbe /> },
    ],
    `/invitations/${TOKEN}`,
  );
  return calls;
}

describe("InvitationPage", () => {
  beforeEach(() => {
    useAuthStore.setState({ status: "anonymous", accessToken: null, user: null });
  });

  it("shows only the preview and offers sign-in or registration when signed out", async () => {
    renderPage();
    expect(await screen.findByTestId("invitation-organization")).toHaveTextContent("Acme");
    expect(screen.getByText("a***@example.com")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in to accept" })).toHaveAttribute(
      "href",
      `/login?next=${encodeURIComponent(`/invitations/${TOKEN}`)}`,
    );
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      `/register?invitation=${TOKEN}`,
    );
    expect(screen.queryByRole("button", { name: /accept invitation/i })).not.toBeInTheDocument();
  });

  it.each([
    ["expired", "This invitation has expired"],
    ["revoked", "This invitation was revoked"],
    ["accepted", "This invitation was already used"],
  ] as const)("explains a %s invitation", async (status, title) => {
    renderPage({ invitation: { ...preview, status } });
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in to accept" })).not.toBeInTheDocument();
  });

  it("reports an unknown link", async () => {
    renderPage({ invitation: problemResponse(404, { code: "not_found", detail: "Not found." }) });
    expect(await screen.findByText("This invitation link is not valid")).toBeInTheDocument();
  });

  it("accepts the invitation when signed in and opens the organization", async () => {
    useAuthStore.setState({ status: "authenticated", accessToken: "token", user: testUser });
    const calls = renderPage({
      accept: () =>
        jsonResponse({
          id: "0193b7c2-0000-7000-8000-0000000000aa",
          name: "Acme",
          slug: "acme",
          status: "active",
          created_at: "2026-12-05T10:00:00Z",
          updated_at: "2026-12-05T10:00:00Z",
          my_roles: [],
        }),
    });
    expect(await screen.findByText(testUser.email)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Accept invitation" }));
    expect(await screen.findByTestId("location")).toHaveTextContent("/o/acme");
    expect(calls).toContain(`POST /api/v1/invitations/${TOKEN}/accept`);
  });

  it("explains an email mismatch and offers to switch accounts", async () => {
    useAuthStore.setState({ status: "authenticated", accessToken: "token", user: testUser });
    renderPage({
      accept: () =>
        problemResponse(403, {
          code: "invitation_email_mismatch",
          detail: "This invitation was sent to a different email address.",
        }),
    });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Accept invitation" }));
    expect(
      await screen.findByText("This invitation is for a different email address"),
    ).toBeInTheDocument();
    expect(screen.getByText(/signed in as ada@example.com/)).toBeInTheDocument();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Sign out and switch account" }));
    await waitFor(() => expect(useAuthStore.getState().status).toBe("anonymous"));
  });

  it("tells an existing member that nothing changed", async () => {
    useAuthStore.setState({ status: "authenticated", accessToken: "token", user: testUser });
    renderPage({
      accept: () =>
        problemResponse(409, { code: "already_member", detail: "You are already a member." }),
    });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Accept invitation" }));
    expect(await screen.findByText("You are already a member of Acme")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to my organizations" })).toHaveAttribute(
      "href",
      "/",
    );
  });
});
