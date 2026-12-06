import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { BudgetFormDialog } from "@/features/llm-usage/budget-form-dialog";
import { validateBudget } from "@/features/llm-usage/budget-validation";
import type { UserSummary } from "@/lib/api/types";
import { ORG_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const ada: UserSummary = {
  id: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
  email: "ada@example.com",
  display_name: "Ada Lovelace",
};

function mockBudgetApi() {
  const bodies: unknown[] = [];
  mockFetch((url, init) => {
    if (init.method === "POST" && url === `/api/v1/organizations/${ORG_ID}/budgets`) {
      bodies.push(jsonBody(init));
      return jsonResponse({ id: "budget-1" }, 201);
    }
    return jsonResponse([]);
  });
  return bodies;
}

function renderDialog(members: UserSummary[] | null = [ada]) {
  const onOpenChange = vi.fn();
  renderWithQuery(
    <BudgetFormDialog
      open
      onOpenChange={onOpenChange}
      organizationId={ORG_ID}
      budget={null}
      members={members}
    />,
  );
  return onOpenChange;
}

describe("BudgetFormDialog", () => {
  it("rejects missing, zero, and over-precise limits without calling the API", async () => {
    const bodies = mockBudgetApi();
    const user = userEvent.setup();
    renderDialog();
    const submit = screen.getByRole("button", { name: /create budget/i });

    await user.click(submit);
    expect(screen.getByText("Enter a limit in USD.")).toBeInTheDocument();

    const limit = screen.getByLabelText("Limit (USD)");
    await user.type(limit, "0");
    await user.click(submit);
    expect(
      screen.getByText("Use an amount greater than 0 with up to 8 decimals."),
    ).toBeInTheDocument();

    await user.clear(limit);
    await user.type(limit, "1.123456789");
    await user.click(submit);
    expect(
      screen.getByText("Use an amount greater than 0 with up to 8 decimals."),
    ).toBeInTheDocument();
    expect(limit).toHaveAttribute("aria-invalid", "true");
    expect(bodies).toHaveLength(0);
  });

  it("creates an organization budget with the entered limit", async () => {
    const bodies = mockBudgetApi();
    const user = userEvent.setup();
    const onOpenChange = renderDialog();

    await user.type(screen.getByLabelText("Limit (USD)"), "25.50");
    await user.click(screen.getByRole("button", { name: /create budget/i }));

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      scope: "organization",
      period: "monthly",
      limit_usd: "25.50",
      enabled: true,
    });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("requires a member for user budgets", async () => {
    const bodies = mockBudgetApi();
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole("combobox", { name: "Applies to" }));
    await user.click(await screen.findByRole("option", { name: "One member" }));
    await user.type(screen.getByLabelText("Limit (USD)"), "5");
    await user.click(screen.getByRole("button", { name: /create budget/i }));
    expect(screen.getByText("Choose the member this budget applies to.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await user.click(screen.getByRole("combobox", { name: "Member" }));
    await user.click(await screen.findByRole("option", { name: "Ada Lovelace · ada@example.com" }));
    await user.click(screen.getByRole("button", { name: /create budget/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      scope: "user",
      user_id: ada.id,
      period: "monthly",
      limit_usd: "5",
      enabled: true,
    });
  });
});

describe("validateBudget", () => {
  const base = {
    scope: "user" as const,
    userId: "",
    period: "daily" as const,
    limit: "10",
    enabled: true,
  };

  it("asks for a UUID when members cannot be listed", () => {
    expect(validateBudget({ ...base, userId: "ada" }, false)).toEqual({
      user_id: ["Enter the member's user ID (a UUID)."],
    });
    expect(validateBudget({ ...base, userId: ada.id }, false)).toEqual({});
  });

  it("accepts organization budgets without a user", () => {
    expect(validateBudget({ ...base, scope: "organization" }, true)).toEqual({});
  });
});
