import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { CreateServiceAccountKeyDialog } from "@/features/service-accounts/service-account-dialogs";
import type { ServiceAccount } from "@/lib/api/service-accounts";
import type { Permission, Role } from "@/lib/api/types";
import { ORG_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const ACCOUNT_ID = "0193b7c2-0000-7000-8000-00000000005a";
const TOKEN = "nxs_sa1234567890_SECRETSECRETSECRETSECRETSECRETSECRET";

const permissions: Permission[] = [
  {
    code: "agent:read",
    scope_level: "workspace",
    category: "agents",
    description: "View agents.",
    grantable_to_api_keys: true,
  },
  {
    code: "agent:execute",
    scope_level: "workspace",
    category: "agents",
    description: "Run agents.",
    grantable_to_api_keys: true,
  },
  {
    code: "audit:read",
    scope_level: "organization",
    category: "audit",
    description: "Read audit events.",
    grantable_to_api_keys: true,
  },
];

const roles: Role[] = [
  {
    id: "r1",
    key: "operator",
    name: "Operator",
    description: "",
    scope_level: "organization",
    is_system: true,
    permissions: ["agent:read", "agent:execute"],
  },
];

const account: ServiceAccount = {
  id: ACCOUNT_ID,
  organization_id: ORG_ID,
  name: "ci-runner",
  description: "",
  status: "active",
  created_by: null,
  created_at: "2026-12-06T10:00:00Z",
  disabled_at: null,
  role_assignments: [
    {
      id: "ra1",
      role: "operator",
      role_name: "Operator",
      scope_type: "organization",
      workspace: null,
      created_at: "2026-12-06T10:00:00Z",
    },
  ],
};

function Harness() {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Reopen
      </button>
      <CreateServiceAccountKeyDialog
        open={open}
        onOpenChange={setOpen}
        organizationId={ORG_ID}
        account={account}
        // You hold agent:read and audit:read; the account holds agent:read and agent:execute.
        heldPermissions={["agent:read", "audit:read"]}
        workspaces={[]}
      />
    </>
  );
}

describe("CreateServiceAccountKeyDialog", () => {
  it("offers scopes held by the account and by you, and shows the secret only once", async () => {
    const bodies: unknown[] = [];
    mockFetch((url, init) => {
      if (url === "/api/v1/permissions") return jsonResponse(permissions);
      if (url === "/api/v1/roles") return jsonResponse(roles);
      if (
        url === `/api/v1/organizations/${ORG_ID}/service-accounts/${ACCOUNT_ID}/api-keys` &&
        init.method === "POST"
      ) {
        bodies.push(jsonBody(init));
        return jsonResponse(
          {
            token: TOKEN,
            api_key: {
              id: "k1",
              name: "deploy",
              prefix: "sa1234567890",
              scopes: ["agent:read"],
              workspace_id: null,
              service_account_id: ACCOUNT_ID,
              status: "active",
              created_at: "2026-12-06T10:00:00Z",
              expires_at: "2027-03-06T10:00:00Z",
              last_used_at: null,
              revoked_at: null,
            },
          },
          201,
        );
      }
      return jsonResponse({ count: 0, next: null, previous: null, results: [] });
    });
    const user = userEvent.setup();
    renderWithQuery(<Harness />);

    expect(await screen.findByLabelText(/agent:read/)).toBeInTheDocument();
    // agent:execute is held only by the account; audit:read only by you.
    expect(screen.queryByLabelText(/agent:execute/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/audit:read/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /create key/i }));
    expect(screen.getByText("Give the key a descriptive name.")).toBeInTheDocument();
    expect(screen.getByText("Select at least one scope.")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Name"), "deploy");
    await user.click(screen.getByLabelText(/agent:read/));
    await user.click(screen.getByRole("button", { name: /create key/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      name: "deploy",
      scopes: ["agent:read"],
      workspace_id: null,
      expires_in_days: 90,
    });
    expect(await screen.findByTestId("api-key-token")).toHaveTextContent(TOKEN);
    expect(screen.getByText(/only once/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "I have stored the key" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Reopen" }));
    expect(
      await screen.findByRole("dialog", { name: /Create API key for ci-runner/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText(TOKEN)).not.toBeInTheDocument();
  });
});
