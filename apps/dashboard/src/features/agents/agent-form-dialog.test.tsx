import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { configToForm, validateConfigForm } from "@/features/agents/agent-config";
import { AgentFormDialog } from "@/features/agents/agent-form-dialog";
import type { Agent } from "@/lib/api/agents";
import { WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse, renderWithQuery } from "@/test/utils";

const research: Agent = {
  id: "0193b7c2-0000-7000-8000-0000000000a1",
  organization_id: "0193b7c2-0000-7000-8000-0000000000aa",
  workspace_id: WORKSPACE_ID,
  key: "research",
  name: "Research",
  description: "",
  current_version: null,
  effective_tools: null,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:00:00Z",
};

function mockApi(respond?: (body: unknown) => Response) {
  const bodies: unknown[] = [];
  mockFetch((url, init) => {
    if (init.method === "POST" && url === "/api/v1/agents") {
      const body = jsonBody(init);
      bodies.push(body);
      return respond ? respond(body) : jsonResponse({ ...research, key: "triage" }, 201);
    }
    if (url.startsWith("/api/v1/agents/skills")) return jsonResponse([]);
    if (url.startsWith("/api/v1/agents?")) return jsonResponse([research]);
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  return bodies;
}

function renderDialog() {
  return renderWithQuery(
    <AgentFormDialog
      open
      onOpenChange={() => {}}
      workspaceId={WORKSPACE_ID}
      canReadKnowledge={false}
    />,
  );
}

describe("validateConfigForm", () => {
  it("mirrors the engine's limits and keeps settings the form does not edit", () => {
    const form = { ...configToForm(), systemPrompt: "Help.", temperature: "3", maxIterations: "0" };
    expect(validateConfigForm(form).errors).toEqual({
      "config.temperature": ["Use a number from 0 to 2."],
      "config.max_iterations": ["Use a whole number from 1 to 50."],
    });
    const valid = validateConfigForm(
      { ...configToForm(), systemPrompt: " Help. ", tokenBudget: "5000", costBudget: "0.5" },
      { system_prompt: "old", retry: { max_model_retries: 2 } },
    );
    expect(valid.config).toMatchObject({
      system_prompt: "Help.",
      model: null,
      token_budget: 5000,
      cost_budget_usd: "0.5",
      retry: { max_model_retries: 2 },
    });
  });
});

describe("AgentFormDialog", () => {
  it("checks the configuration before sending and creates the agent", async () => {
    const bodies = mockApi();
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole("button", { name: /create agent/i }));
    expect(screen.getByText("Give the agent a name.")).toBeInTheDocument();
    expect(screen.getByText("Describe what the agent does.")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Name"), "Ticket Triage");
    expect(screen.getByLabelText("Key")).toHaveValue("ticket-triage");
    await user.type(screen.getByLabelText("System prompt"), "Classify tickets.");
    // Delegation without a sub-agent and a broken output schema are caught locally.
    await user.click(screen.getByLabelText("Delegate to agent"));
    await user.type(screen.getByLabelText("Output schema (optional JSON Schema)"), "{{not json");
    await user.click(screen.getByRole("button", { name: /create agent/i }));
    expect(screen.getByText("Delegation needs at least one sub-agent.")).toBeInTheDocument();
    expect(screen.getByText("The output schema is not valid JSON.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await user.click(await screen.findByLabelText(/Research/));
    await user.clear(screen.getByLabelText("Output schema (optional JSON Schema)"));
    await user.click(screen.getByLabelText("Knowledge search"));
    await user.click(screen.getByRole("button", { name: /create agent/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({
      workspace_id: WORKSPACE_ID,
      key: "ticket-triage",
      name: "Ticket Triage",
      config: {
        system_prompt: "Classify tickets.",
        tools: ["knowledge_search", "delegate_to_agent"],
        sub_agents: ["research"],
        output_schema: null,
      },
    });
  });

  it("shows the API's field errors on the matching inputs", async () => {
    mockApi(() =>
      problemResponse(400, {
        code: "validation_error",
        detail: "The request is not valid.",
        errors: [
          {
            field: "config.output_schema",
            code: "value_error",
            message:
              "Value error, Invalid JSON Schema: 'nope' is not valid under any of the given schemas",
          },
        ],
      }),
    );
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText("Name"), "Triage");
    await user.type(screen.getByLabelText("System prompt"), "Classify tickets.");
    await user.type(
      screen.getByLabelText("Output schema (optional JSON Schema)"),
      '{{"type": "nope"}',
    );
    await user.click(screen.getByRole("button", { name: /create agent/i }));
    expect(await screen.findByText(/Invalid JSON Schema/)).toBeInTheDocument();
    expect(screen.getByLabelText("Output schema (optional JSON Schema)")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("reports a key that is already used", async () => {
    mockApi(() =>
      problemResponse(409, { code: "conflict", detail: "An agent with this key already exists." }),
    );
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText("Name"), "Research");
    await user.type(screen.getByLabelText("System prompt"), "Find facts.");
    await user.click(screen.getByRole("button", { name: /create agent/i }));
    expect(await screen.findByText("An agent with this key already exists.")).toBeInTheDocument();
  });

  it("offers enabled MCP tools from the hub's catalog and keeps working when it is forbidden", async () => {
    const bodies: unknown[] = [];
    let catalogStatus = 200;
    mockFetch((url, init) => {
      if (init.method === "POST" && url === "/api/v1/agents") {
        bodies.push(jsonBody(init));
        return jsonResponse({ ...research, key: "desk-agent" }, 201);
      }
      if (url.startsWith("/api/v1/integrations/tools/catalog"))
        return catalogStatus === 200
          ? jsonResponse([
              {
                name: "desk/search_tickets",
                description: "Search tickets.",
                input_schema: {},
                risk_category: "read_only",
                requires_approval: false,
                permission: "tool:execute_read",
              },
              {
                name: "desk/notify_customer",
                description: "Message the customer.",
                input_schema: {},
                risk_category: "external_write",
                requires_approval: true,
                permission: "tool:execute_write",
              },
            ])
          : problemResponse(403, { code: "permission_denied", detail: "Missing permission." });
      if (url.startsWith("/api/v1/agents/skills")) return jsonResponse([]);
      if (url.startsWith("/api/v1/agents?")) return jsonResponse([research]);
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    const user = userEvent.setup();
    const { unmount } = renderWithQuery(
      <AgentFormDialog
        open
        onOpenChange={() => {}}
        workspaceId={WORKSPACE_ID}
        canReadKnowledge={false}
        canReadIntegrations
      />,
    );
    const notify = await screen.findByLabelText(/desk\/notify_customer/);
    expect(screen.getByText("Approval required")).toBeInTheDocument();
    expect(screen.getByText("External write")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Name"), "Desk agent");
    await user.type(screen.getByLabelText("System prompt"), "Help customers.");
    await user.click(notify);
    await user.click(screen.getByRole("button", { name: /create agent/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ config: { mcp_tools: ["desk/notify_customer"] } });
    unmount();

    catalogStatus = 403;
    renderWithQuery(
      <AgentFormDialog
        open
        onOpenChange={() => {}}
        workspaceId={WORKSPACE_ID}
        canReadKnowledge={false}
        canReadIntegrations
      />,
    );
    expect(
      await screen.findByText(
        "You can't browse MCP tools in this workspace. Configured tools are kept.",
      ),
    ).toBeInTheDocument();
  });
});
