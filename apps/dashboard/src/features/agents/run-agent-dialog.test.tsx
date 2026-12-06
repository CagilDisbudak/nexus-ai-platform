import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { RunAgentDialog, SDLC_SAMPLE_TASK } from "@/features/agents/run-agent-dialog";
import type { Agent } from "@/lib/api/agents";
import type { Repository, RepositoryVersion } from "@/lib/api/repositories";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import {
  jsonBody,
  jsonResponse,
  LocationProbe,
  mockFetch,
  problemResponse,
  requestHeader,
} from "@/test/utils";

const EXECUTION_ID = "0193b7c2-0000-7000-8000-0000000000e1";
const READY_ID = "0193b7c2-0000-7000-8000-0000000000c0";

function agent(key: string, name: string, tools: Agent["effective_tools"] = null): Agent {
  return {
    id: `0193b7c2-0000-7000-8000-0000000000${key === "sdlc" ? "a1" : "a2"}`,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    key,
    name,
    description: "",
    current_version: null,
    effective_tools: tools,
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
  };
}

function repository(id: string, name: string, status: RepositoryVersion["status"]): Repository {
  const version: RepositoryVersion = {
    id: `${id.slice(0, -2)}v1`,
    repository_id: id,
    number: 1,
    status,
    stage: status,
    progress: status === "ready" ? 100 : 40,
    attempts: 1,
    error_code: null,
    error_message: null,
    commit_sha: null,
    content_hash: null,
    snapshot_bytes: null,
    deduplicated_from_id: null,
    stats: {},
    embedding_model: null,
    created_at: "2026-12-06T10:00:00Z",
    completed_at: null,
  };
  return {
    id,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    name,
    source: { type: "sample", url: null, ref: null, sample: "banking-api", filename: null },
    latest_version: version,
    current_version: status === "ready" ? version : null,
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
  };
}

function renderDialog(
  subject: Agent,
  {
    repositories = [],
    canReadRepositories = true,
    submit = () => jsonResponse({ id: EXECUTION_ID }, 201),
  }: {
    repositories?: Repository[];
    canReadRepositories?: boolean;
    submit?: () => Response;
  } = {},
) {
  const submissions: RequestInit[] = [];
  const calls: string[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/knowledge/repositories?workspace_id=${WORKSPACE_ID}`)
      return jsonResponse(repositories);
    if (url === "/api/v1/agents/executions" && init.method === "POST") {
      submissions.push(init);
      return submit();
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(
    <>
      <RunAgentDialog
        open
        onOpenChange={() => {}}
        agent={subject}
        workspace={testWorkspace}
        canReadRepositories={canReadRepositories}
      />
      <LocationProbe />
    </>,
    { path: "*", initialPath: "/o/acme/w/default/agents", permissions: [] },
  );
  return { submissions, calls };
}

describe("RunAgentDialog", () => {
  it("requires a repository for the SDLC agent and prefills the sample task", async () => {
    const { submissions } = renderDialog(agent("sdlc", "Agentic SDLC"));
    const user = userEvent.setup();
    expect(screen.getByLabelText("Task")).toHaveValue(SDLC_SAMPLE_TASK);
    expect(
      await screen.findByText("No repository is ready yet. Connect one under Repositories."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Run agent" }));
    expect(
      screen.getByText("Choose a repository: the SDLC agents change code in one."),
    ).toBeInTheDocument();
    expect(submissions).toHaveLength(0);
  });

  it("offers only ready repositories and sends the chosen one as the execution context", async () => {
    const { submissions } = renderDialog(agent("sdlc", "Agentic SDLC"), {
      repositories: [
        repository(READY_ID, "banking-api", "ready"),
        repository("0193b7c2-0000-7000-8000-0000000000d0", "still-indexing", "processing"),
      ],
    });
    const user = userEvent.setup();
    const select = await screen.findByRole("combobox", { name: "Repository" });
    await waitFor(() => expect(select).toHaveTextContent("banking-api"));
    await user.click(select);
    expect(screen.getByRole("option", { name: "banking-api" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "still-indexing" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: "Run agent" }));
    await waitFor(() => expect(submissions).toHaveLength(1));
    expect(jsonBody(submissions[0])).toEqual({
      workspace_id: WORKSPACE_ID,
      agent: "sdlc",
      task: SDLC_SAMPLE_TASK,
      context: { repository_id: READY_ID },
    });
    expect(requestHeader(submissions[0], "Idempotency-Key")).toMatch(/.+/);
    expect(await screen.findByTestId("location")).toHaveTextContent(
      `/o/acme/w/default/executions/${EXECUTION_ID}`,
    );
  });

  it("keeps the repository optional for other agents", async () => {
    const { submissions } = renderDialog(agent("research", "Research"), {
      repositories: [repository(READY_ID, "banking-api", "ready")],
    });
    const user = userEvent.setup();
    expect(screen.getByLabelText("Task")).toHaveValue("");
    const select = await screen.findByRole("combobox", { name: "Repository (optional)" });
    expect(select).toHaveTextContent("No repository");
    await user.type(screen.getByLabelText("Task"), "How long do refunds take?");
    await user.click(screen.getByRole("button", { name: "Run agent" }));
    await waitFor(() => expect(submissions).toHaveLength(1));
    expect(jsonBody(submissions[0])).toEqual({
      workspace_id: WORKSPACE_ID,
      agent: "research",
      task: "How long do refunds take?",
    });
  });

  it("shows the engine's repository check on the field", async () => {
    renderDialog(agent("sdlc", "Agentic SDLC"), {
      repositories: [repository(READY_ID, "banking-api", "ready")],
      submit: () =>
        problemResponse(400, {
          code: "unknown_repository",
          detail: "The repository does not exist in this workspace or cannot be read.",
        }),
    });
    const user = userEvent.setup();
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Repository" })).toHaveTextContent("banking-api"),
    );
    await user.click(screen.getByRole("button", { name: "Run agent" }));
    expect(
      await screen.findByText("The repository does not exist in this workspace or cannot be read."),
    ).toBeInTheDocument();
  });

  it("explains that listing repositories needs repository:read", () => {
    const { calls } = renderDialog(agent("sdlc", "Agentic SDLC"), { canReadRepositories: false });
    expect(screen.getByText("Listing repositories requires repository:read.")).toBeInTheDocument();
    expect(calls.some((call) => call.includes("/repositories"))).toBe(false);
  });
});
