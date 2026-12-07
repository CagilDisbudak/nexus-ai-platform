import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { WorkflowRunPage } from "@/features/workflows/workflow-run-page";
import { WorkflowsPage } from "@/features/workflows/workflows-page";
import type { FeatureFlag, WorkflowRun } from "@/lib/api/workflows";
import { ORG_ID, renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch } from "@/test/utils";

const RUN_ID = "0193b7c2-0000-7000-8000-0000000f0001";
const WORKFLOW_ID = "0193b7c2-0000-7000-8000-0000000f0002";

function flags(workflowsOn = true): FeatureFlag[] {
  return [
    {
      key: "workflows",
      description: "",
      default: true,
      enabled: true,
      workspace_overrides: workflowsOn ? {} : { [WORKSPACE_ID]: false },
    },
    {
      key: "workflow_http_requests",
      description: "",
      default: false,
      enabled: false,
      workspace_overrides: {},
    },
  ];
}

const workspace = (permissions: string[]) =>
  jsonResponse({ ...testWorkspace, my_permissions: permissions });

describe("Workflows", () => {
  it("lists workflows with their validity and published version", async () => {
    mockFetch((url) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`) return workspace(["workflow:read"]);
      if (url === `/api/v1/organizations/${ORG_ID}/feature-flags`) return jsonResponse(flags());
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}/workflows`)
        return jsonResponse([
          {
            id: WORKFLOW_ID,
            workspace_id: WORKSPACE_ID,
            name: "Document approval",
            description: "Route documents",
            revision: 3,
            latest_version: 2,
            template: "document_approval",
            valid: true,
            problems: [],
            required_permissions: ["workflow:execute"],
            created_at: "2026-12-07T10:00:00Z",
            updated_at: "2026-12-07T10:00:00Z",
          },
        ]);
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<WorkflowsPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/workflows",
      initialPath: "/o/acme/w/default/workflows",
      permissions: [],
    });
    const link = await screen.findByRole("link", { name: "Document approval" });
    const row = link.closest("tr");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText("Valid")).toBeInTheDocument();
    expect(within(row as HTMLElement).getByText("v2")).toBeInTheDocument();
    // Without workflow:manage there is no create button and no dead-letter tab.
    expect(screen.queryByRole("button", { name: /new workflow/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /dead letters/i })).not.toBeInTheDocument();
  });

  it("explains when the workflows flag is off", async () => {
    mockFetch((url) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`) return workspace(["workflow:read"]);
      if (url === `/api/v1/organizations/${ORG_ID}/feature-flags`)
        return jsonResponse(flags(false));
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<WorkflowsPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/workflows",
      initialPath: "/o/acme/w/default/workflows",
      permissions: [],
    });
    expect(
      await screen.findByText("Workflows are turned off for this workspace"),
    ).toBeInTheDocument();
  });

  it("replays a dead letter", async () => {
    const user = userEvent.setup();
    let status = "open";
    const replayed: string[] = [];
    mockFetch((url, init) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
        return workspace(["workflow:read", "workflow:manage"]);
      if (url === `/api/v1/organizations/${ORG_ID}/feature-flags`) return jsonResponse(flags());
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}/workflows`) return jsonResponse([]);
      const letter = {
        id: "dl1",
        source: "kafka",
        topic: "nexus.approvals.v1",
        key: "a1",
        workspace_id: WORKSPACE_ID,
        payload: {},
        reason: "NotWaitingError('The process is not waiting')",
        history: [{ attempt: 1 }, { attempt: 2 }],
        status,
        resolved_by: null,
        resolved_at: null,
        created_at: "2026-12-07T10:00:00Z",
      };
      if (url === `/api/v1/workflow-dead-letters?workspace_id=${WORKSPACE_ID}`)
        return jsonResponse([letter]);
      if (url === "/api/v1/workflow-dead-letters/dl1/replay" && init.method === "POST") {
        replayed.push("dl1");
        status = "replayed";
        return jsonResponse({ outcome: "replayed", dead_letter: { ...letter, status } });
      }
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<WorkflowsPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/workflows",
      initialPath: "/o/acme/w/default/workflows",
      permissions: [],
    });
    await user.click(await screen.findByRole("tab", { name: /dead letters/i }));
    expect(await screen.findByText(/NotWaitingError/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /replay/i }));
    expect(await screen.findByText("replayed")).toBeInTheDocument();
    expect(replayed).toEqual(["dl1"]);
  });

  it("shows a failed run with its compensations and timeline", async () => {
    const run: WorkflowRun = {
      id: RUN_ID,
      workflow_id: WORKFLOW_ID,
      version: 1,
      status: "failed",
      process_instance_id: "pi",
      inputs: { ticket: "Printer" },
      outputs: {},
      error: {
        node: "push",
        code: "tool_error",
        message: "Repository not found",
        compensations: [
          { kind: "cancel_approval", status: "compensated", description: "Approval request Ship" },
          {
            kind: "irreversible",
            status: "irreversible_reported",
            description:
              "external_write through github/create_issue cannot be undone automatically.",
          },
        ],
      },
      idempotency_key: "k",
      started_at: "2026-12-07T10:00:00Z",
      ended_at: "2026-12-07T10:01:00Z",
      cancel_reason: "",
      activities: [
        { id: "start", type: "startEvent", name: "Start", started_at: "t", ended_at: "t" },
        { id: "push", type: "serviceTask", name: "Create issue", started_at: "t", ended_at: "t" },
      ],
      graph: {
        nodes: [
          { id: "start", type: "start", position: { x: 0, y: 0 } },
          { id: "push", type: "mcp_tool", label: "Create issue", position: { x: 200, y: 0 } },
        ],
        edges: [{ id: "start__push", source: "start", target: "push", kind: "next" }],
      },
    };
    mockFetch((url) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
        return workspace(["workflow:read", "workflow:execute"]);
      if (url === `/api/v1/organizations/${ORG_ID}/feature-flags`) return jsonResponse(flags());
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}/workflow-runs/${RUN_ID}`)
        return jsonResponse(run);
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}/workflows/catalog`)
        return jsonResponse({ nodes: [], templates: [] });
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<WorkflowRunPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/workflow-runs/:runId",
      initialPath: `/o/acme/w/default/workflow-runs/${RUN_ID}`,
      permissions: [],
    });
    expect(await screen.findByText("Failed at push")).toBeInTheDocument();
    expect(screen.getByText("Repository not found")).toBeInTheDocument();
    expect(screen.getByText("cannot be undone")).toBeInTheDocument();
    expect(screen.getByText("compensated")).toBeInTheDocument();
    const timeline = screen.getByRole("list", { name: "Activities" });
    expect(within(timeline).getByText("Create issue")).toBeInTheDocument();
    // A finished run offers no pause or cancel.
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });
});
