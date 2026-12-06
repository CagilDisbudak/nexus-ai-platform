import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { TryToolDialog } from "@/features/integrations/try-tool-dialog";
import { mcpTool } from "@/test/integrations";
import { renderOrgRoute, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const APPROVAL_ID = "0193b7c2-0000-7000-8000-0000000000f9";

function renderDialog(respond: (body: Record<string, unknown>) => Response) {
  const bodies: Record<string, unknown>[] = [];
  mockFetch((url, init) => {
    if (init.method === "POST" && url === "/api/v1/integrations/tools/invoke") {
      const body = jsonBody(init) as Record<string, unknown>;
      bodies.push(body);
      return respond(body);
    }
    return jsonResponse({ count: 0, results: [] });
  });
  renderOrgRoute(
    <TryToolDialog
      tool={mcpTool({ enabled: true, review_state: "reviewed" })}
      workspaceId={WORKSPACE_ID}
      onOpenChange={() => {}}
    />,
    {
      path: "/o/:orgSlug/w/:workspaceSlug/integrations/:serverId",
      initialPath: "/o/acme/w/default/integrations/s1",
      permissions: [],
    },
  );
  return bodies;
}

async function call(args: string) {
  const user = userEvent.setup();
  const field = await screen.findByLabelText("Arguments (JSON)");
  await user.clear(field);
  // userEvent treats "{" as a key descriptor; paste the JSON instead.
  await user.click(field);
  await user.paste(args);
  await user.click(screen.getByRole("button", { name: "Call tool" }));
  return user;
}

describe("TryToolDialog", () => {
  it("turns approval_required into a link to the approval and reuses its ID", async () => {
    const bodies = renderDialog((body) =>
      body.approval_id
        ? problemResponse(409, {
            code: "approval_rejected",
            title: "Conflict",
            detail: "The approval request was rejected.",
            decision_comment: "Do not contact this customer again.",
          })
        : problemResponse(409, {
            code: "approval_required",
            title: "Conflict",
            detail:
              "Calling desk/notify_customer (external write) needs an approval of these exact arguments.",
            approval: {
              id: APPROVAL_ID,
              status: "pending",
              action_hash: "ab".repeat(32),
              expires_at: "2026-12-07T10:00:00Z",
            },
          }),
    );
    const user = await call('{"ticket_id": "SD-1001", "message": "Refund issued"}');

    expect(await screen.findByText("Approval requested")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open approval request/ })).toHaveAttribute(
      "href",
      `/o/acme/approvals/${APPROVAL_ID}`,
    );
    expect(screen.getByText(`sha256 ${"ab".repeat(32)}`)).toBeInTheDocument();
    expect(bodies[0]).toMatchObject({
      workspace_id: WORKSPACE_ID,
      tool: "desk/notify_customer",
      arguments: { ticket_id: "SD-1001", message: "Refund issued" },
      approval_id: null,
    });
    expect(screen.getByLabelText("Approval ID (optional)")).toHaveValue(APPROVAL_ID);

    // Calling again sends the approval; a rejection shows its code and the approver's comment.
    await user.click(screen.getByRole("button", { name: "Call tool" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toMatchObject({ approval_id: APPROVAL_ID });
    expect(await screen.findByText("approval_rejected")).toBeInTheDocument();
    expect(screen.getByText("An approver rejected this call.")).toBeInTheDocument();
    expect(screen.getByTestId("decision-comment")).toHaveTextContent(
      "Approver's comment: Do not contact this customer again.",
    );
  });

  it("shows the result as untrusted text and checks the JSON locally", async () => {
    const bodies = renderDialog(() =>
      jsonResponse({
        invocation_id: "0193b7c2-0000-7000-8000-0000000000f1",
        tool: "desk/notify_customer",
        risk_category: "read_only",
        status: "completed",
        is_error: false,
        content: '{"tickets": [{"id": "SD-1001"}]} <script>alert(1)</script>',
        truncated: true,
        output_bytes: 16384,
        duration_ms: 42,
        approval_id: null,
      }),
    );
    await call("[1, 2]");
    expect(screen.getByText("The arguments must be a JSON object.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await call('{"query": "refund"}');
    const output = await screen.findByTestId("tool-output");
    expect(output).toHaveTextContent('{"tickets": [{"id": "SD-1001"}]} <script>alert(1)</script>');
    expect(output.querySelector("script")).toBeNull();
    expect(screen.getByText("Returned by the tool (untrusted)")).toBeInTheDocument();
    expect(screen.getByText("Truncated")).toBeInTheDocument();
  });
});
