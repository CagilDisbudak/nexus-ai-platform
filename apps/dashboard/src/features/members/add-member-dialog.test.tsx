import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AddMemberDialog } from "@/features/members/add-member-dialog";
import { validateGrants } from "@/features/members/grants";
import type { Role } from "@/lib/api/types";
import {
  jsonBody,
  jsonResponse,
  mockFetch,
  problemResponse,
  renderWithQuery,
  urlOf,
} from "@/test/utils";

const ORG_ID = "0193b7c2-0000-7000-8000-000000000001";
const roles: Role[] = [
  {
    id: "r1",
    key: "developer",
    name: "Developer",
    description: "",
    scope_level: "organization",
    is_system: true,
    permissions: [],
  },
  {
    id: "r2",
    key: "viewer",
    name: "Viewer",
    description: "",
    scope_level: "organization",
    is_system: true,
    permissions: [],
  },
  {
    id: "r3",
    key: "platform_admin",
    name: "Platform Administrator",
    description: "",
    scope_level: "platform",
    is_system: true,
    permissions: [],
  },
];

function renderDialog() {
  const onOpenChange = vi.fn();
  renderWithQuery(
    <AddMemberDialog
      open
      onOpenChange={onOpenChange}
      organizationId={ORG_ID}
      roles={roles}
      workspaces={[]}
    />,
  );
  return { onOpenChange, user: userEvent.setup() };
}

describe("AddMemberDialog", () => {
  it("rejects an invalid email without calling the API", async () => {
    const fetchSpy = mockFetch(() => jsonResponse({}));
    const { user } = renderDialog();
    await user.type(screen.getByLabelText("Email"), "not-an-email");
    await user.click(screen.getByRole("button", { name: "Add member" }));
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("requires a role for every grant row", async () => {
    const fetchSpy = mockFetch(() => jsonResponse({}));
    const { user } = renderDialog();
    await user.type(screen.getByLabelText("Email"), "grace@example.com");
    await user.click(screen.getByRole("button", { name: /add another role/i }));
    await user.click(screen.getByRole("button", { name: "Add member" }));
    expect(screen.getByText("Select a role for every row.")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("submits the member with organization-wide grants and closes on success", async () => {
    const fetchSpy = mockFetch(() =>
      jsonResponse(
        {
          id: "m1",
          user: { id: "u2", email: "grace@example.com", display_name: "Grace Hopper" },
          status: "active",
          joined_at: "2026-12-05T10:00:00Z",
          role_assignments: [],
        },
        201,
      ),
    );
    const { user, onOpenChange } = renderDialog();
    await user.type(screen.getByLabelText("Email"), "grace@example.com");
    await user.click(screen.getByRole("button", { name: "Add member" }));

    await vi.waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    const [url, init] = fetchSpy.mock.calls[0] ?? [];
    expect(urlOf(url)).toBe(`/api/v1/organizations/${ORG_ID}/members`);
    expect(jsonBody(init)).toEqual({
      email: "grace@example.com",
      role_assignments: [{ role: "developer", workspace_id: null }],
    });
  });

  it("shows the server's field error for unknown accounts", async () => {
    mockFetch(() =>
      problemResponse(400, {
        code: "validation_error",
        detail: "One or more fields are invalid.",
        errors: [
          {
            field: "email",
            code: "invalid",
            message: "No active account is registered with this email address.",
          },
        ],
      }),
    );
    const { user } = renderDialog();
    await user.type(screen.getByLabelText("Email"), "ghost@example.com");
    await user.click(screen.getByRole("button", { name: "Add member" }));
    expect(
      await screen.findByText("No active account is registered with this email address."),
    ).toBeInTheDocument();
  });
});

describe("validateGrants", () => {
  it("detects duplicates and missing roles", () => {
    expect(validateGrants([])).toBe("Assign at least one role.");
    expect(
      validateGrants([
        { key: 1, role: "viewer", scope: "organization" },
        { key: 2, role: "viewer", scope: "organization" },
      ]),
    ).toMatch(/only be assigned once/);
    expect(validateGrants([{ key: 1, role: "viewer", scope: "organization" }])).toBeNull();
  });
});
