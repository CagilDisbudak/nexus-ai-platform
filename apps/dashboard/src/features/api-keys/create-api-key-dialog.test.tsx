import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { CreateApiKeyDialog } from "@/features/api-keys/create-api-key-dialog";
import type { Permission } from "@/lib/api/types";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const ORG_ID = "0193b7c2-0000-7000-8000-000000000001";
const TOKEN = "nxs_abcdefghijkl_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopq";

const permissions: Permission[] = [
  {
    code: "organization:read",
    scope_level: "organization",
    category: "organization",
    description: "View the organization profile.",
    grantable_to_api_keys: true,
  },
  {
    code: "member:manage",
    scope_level: "organization",
    category: "members",
    description: "Manage members.",
    grantable_to_api_keys: false,
  },
  {
    code: "audit:read",
    scope_level: "organization",
    category: "audit",
    description: "Read audit events.",
    grantable_to_api_keys: true,
  },
];

function Harness({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Reopen
      </button>
      <CreateApiKeyDialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          onOpenChange(next);
        }}
        organizationId={ORG_ID}
        heldPermissions={["organization:read", "member:manage"]}
        workspaces={[]}
      />
    </>
  );
}

describe("CreateApiKeyDialog", () => {
  it("offers only grantable permissions the user holds, and shows the token exactly once", async () => {
    const fetchSpy = mockFetch((url, init) => {
      if (url === "/api/v1/permissions") return jsonResponse(permissions);
      if (url === `/api/v1/organizations/${ORG_ID}/api-keys` && init.method === "POST") {
        return jsonResponse(
          {
            token: TOKEN,
            api_key: {
              id: "key-1",
              name: "ci",
              prefix: "abcdefghijkl",
              scopes: ["organization:read"],
              workspace_id: null,
              owner: { id: "u1", email: "ada@example.com", display_name: "Ada" },
              status: "active",
              created_at: "2026-12-05T10:00:00Z",
              expires_at: "2027-03-05T10:00:00Z",
              last_used_at: null,
              revoked_at: null,
            },
          },
          201,
        );
      }
      return jsonResponse({ count: 0, next: null, previous: null, results: [] });
    });
    const onOpenChange = vi.fn();
    const user = userEvent.setup();
    renderWithQuery(<Harness onOpenChange={onOpenChange} />);

    // member:manage is held but not grantable; audit:read is grantable but not held.
    expect(await screen.findByLabelText(/organization:read/)).toBeInTheDocument();
    expect(screen.queryByText("member:manage")).not.toBeInTheDocument();
    expect(screen.queryByText("audit:read")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Name"), "ci");
    await user.click(screen.getByLabelText(/organization:read/));
    await user.click(screen.getByRole("button", { name: /create key/i }));

    expect(await screen.findByTestId("api-key-token")).toHaveTextContent(TOKEN);
    expect(screen.getByText(/only once/)).toBeInTheDocument();
    const post = fetchSpy.mock.calls.find(([, init]) => init?.method === "POST");
    expect(jsonBody(post?.[1])).toEqual({
      name: "ci",
      scopes: ["organization:read"],
      workspace_id: null,
      expires_in_days: 90,
    });

    await user.click(screen.getByRole("button", { name: "I have stored the key" }));
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
    await waitFor(() => expect(screen.queryByTestId("api-key-token")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Reopen" }));
    expect(await screen.findByRole("heading", { name: "Create API key" })).toBeInTheDocument();
    expect(screen.queryByText(TOKEN)).not.toBeInTheDocument();
  });

  it("validates the form before calling the API", async () => {
    const fetchSpy = mockFetch(() => jsonResponse(permissions));
    const user = userEvent.setup();
    renderWithQuery(<Harness onOpenChange={vi.fn()} />);
    await screen.findByLabelText(/organization:read/);

    await user.click(screen.getByRole("button", { name: /create key/i }));

    expect(screen.getByText("Give the key a descriptive name.")).toBeInTheDocument();
    expect(screen.getByText("Select at least one scope.")).toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });
});
