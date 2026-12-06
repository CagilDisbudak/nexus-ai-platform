import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ToolReviewDialog } from "@/features/integrations/tool-review-dialog";
import type { McpTool } from "@/lib/api/integrations";
import { mcpTool } from "@/test/integrations";
import { WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse, renderWithQuery } from "@/test/utils";

function renderDialog(tool: McpTool, respond?: (body: unknown) => Response) {
  const bodies: unknown[] = [];
  mockFetch((url, init) => {
    if (init.method === "PATCH" && url === `/api/v1/integrations/tools/${tool.id}`) {
      const body = jsonBody(init);
      bodies.push(body);
      return respond
        ? respond(body)
        : jsonResponse({ ...tool, ...(body as object), review_state: "reviewed" });
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  const onOpenChange = vi.fn();
  renderWithQuery(
    <ToolReviewDialog tool={tool} workspaceId={WORKSPACE_ID} onOpenChange={onOpenChange} />,
  );
  return { bodies, onOpenChange };
}

describe("ToolReviewDialog", () => {
  it("explains each risk category and enables the tool with the confirmed category", async () => {
    const tool = mcpTool({
      name: "search_tickets",
      qualified_name: "desk/search_tickets",
      description: "Search service desk tickets.",
      suggested_risk: "internal_write",
      risk_category: "internal_write",
      requires_approval: false,
    });
    const { bodies, onOpenChange } = renderDialog(tool);
    const user = userEvent.setup();

    // The server's description is shown as untrusted data, and its suggestion is only a hint.
    expect(screen.getByText("Reported by the server (untrusted)")).toBeInTheDocument();
    expect(screen.getByText("Search service desk tickets.")).toBeInTheDocument();
    const explanation = screen.getByTestId("risk-explanation");
    expect(explanation).toHaveTextContent(
      "Internal write: Callers need tool:execute_write. No approval is needed unless you require one below.",
    );

    // Internal writes can require approval; the explanation follows the toggle.
    await user.click(screen.getByLabelText("Require an approval for every call"));
    expect(explanation).toHaveTextContent("Calls need an approval of their exact arguments");

    await user.click(screen.getByRole("radio", { name: /External write/ }));
    expect(explanation).toHaveTextContent(
      "External write: Callers need tool:execute_write. Every call needs an approval of its exact arguments.",
    );
    expect(screen.queryByLabelText("Require an approval for every call")).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /Read-only/ }));
    expect(explanation).toHaveTextContent(
      "Read-only: Callers need tool:execute_read. No approval is needed.",
    );

    // A new tool is enabled by the review unless the reviewer unticks it.
    expect(screen.getByLabelText("Enable this tool")).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Save and enable" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      risk_category: "read_only",
      enabled: true,
      approval_required: false,
    });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("validates limits, can save without enabling, and warns about changed tools", async () => {
    const tool = mcpTool({ review_state: "changed", max_output_bytes: 4096 });
    const { bodies } = renderDialog(tool);
    const user = userEvent.setup();

    expect(screen.getByText(/changed this tool's description/)).toBeInTheDocument();
    const output = screen.getByLabelText("Output limit in bytes (optional)");
    await user.clear(output);
    await user.type(output, "12");
    await user.type(screen.getByLabelText("Timeout in seconds (optional)"), "45");
    await user.click(screen.getByLabelText("Enable this tool"));
    await user.click(screen.getByRole("button", { name: "Save review" }));
    expect(screen.getByText("Use a whole number from 1,024 to 1,048,576.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await user.clear(output);
    await user.click(screen.getByRole("button", { name: "Save review" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    // Clearing a limit sends null (back to the default); the tool stays disabled.
    expect(bodies[0]).toEqual({
      risk_category: "external_write",
      enabled: false,
      approval_required: false,
      max_output_bytes: null,
      timeout_seconds: 45,
    });
  });

  it("shows the hub's refusal", async () => {
    const tool = mcpTool();
    renderDialog(tool, () =>
      problemResponse(409, {
        code: "invalid_tool_schema",
        title: "Conflict",
        detail: "The tool's input schema is invalid.",
      }),
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Save and enable" }));
    expect(await screen.findByText(/The tool's input schema is invalid/)).toBeInTheDocument();
  });
});
