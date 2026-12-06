import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ExecutionDetailPage } from "@/features/agents/execution-detail-page";
import type { ExecutionDetail, ExecutionStatus } from "@/lib/api/agents";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch, problemResponse, requestHeader, urlOf } from "@/test/utils";

const ID = "0193b7c2-0000-7000-8000-0000000000e1";
const CHILD = "0193b7c2-0000-7000-8000-0000000000e2";

function detail(
  status: ExecutionStatus,
  overrides: Partial<ExecutionDetail> = {},
): ExecutionDetail {
  return {
    id: ID,
    agent_id: "0193b7c2-0000-7000-8000-0000000000a1",
    agent_key: "supervisor",
    agent_version: 1,
    parent_execution_id: null,
    root_execution_id: ID,
    depth: 0,
    status,
    task: "How long do refunds take?",
    output: null,
    error_code: null,
    error_message: null,
    iterations: 0,
    attempts: 1,
    tokens_used: 0,
    cost_usd: "0",
    token_budget: null,
    cost_budget_usd: null,
    deadline_at: "2026-12-06T10:05:00Z",
    requested_by: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
    created_at: "2026-12-06T10:00:00Z",
    started_at: "2026-12-06T10:00:01Z",
    completed_at: null,
    children: [],
    tool_invocations: [],
    artifacts: [],
    skills: [],
    granted_permissions: ["agent:execute", "model:invoke"],
    ...overrides,
  };
}

function event(id: string, type: string, payload: Record<string, unknown>, execution = ID): string {
  const data = { execution_id: execution, created_at: "2026-12-06T10:00:02Z", ...payload };
  return `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify(data)}\n\n`;
}

function sse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    }),
    { headers: { "Content-Type": "text/event-stream" } },
  );
}

function renderPage({
  details,
  streams,
  onPost,
}: {
  details: () => ExecutionDetail;
  streams: ((init: RequestInit) => Response)[];
  onPost?: (url: string) => Response;
}) {
  const calls: string[] = [];
  const fetchSpy = mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({
        ...testWorkspace,
        my_permissions: ["agent:read", "agent:execute"],
      });
    if (url === `/api/v1/agents/executions/${ID}/stream`) {
      const next = streams.shift();
      if (!next) return new Promise<Response>(() => {}); // stays open (no further events)
      return next(init);
    }
    if (init.method === "POST" && onPost) return onPost(url);
    if (url === `/api/v1/agents/executions/${ID}`) return jsonResponse(details());
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<ExecutionDetailPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/executions/:executionId",
    initialPath: `/o/acme/w/default/executions/${ID}`,
    permissions: [],
  });
  return { calls, fetchSpy };
}

describe("ExecutionDetailPage", () => {
  it("renders the streamed timeline, including sub-agents, and refreshes when the stream ends", async () => {
    let finished = false;
    renderPage({
      details: () =>
        finished
          ? detail("COMPLETED", {
              output: "Refunds take 14 days.",
              completed_at: "2026-12-06T10:00:09Z",
              tokens_used: 420,
              skills: [
                {
                  id: "0193b7c2-0000-7000-8000-0000000000b2",
                  name: "refund-answers",
                  version: "1.0.0",
                  allowed_tools: ["knowledge_search"],
                  content_hash: "cd".repeat(32),
                },
              ],
              children: [{ ...detail("COMPLETED"), id: CHILD, agent_key: "research", depth: 1 }],
              tool_invocations: [
                {
                  id: "0193b7c2-0000-7000-8000-0000000000f1",
                  execution_id: ID,
                  call_key: "c1",
                  tool: "create_report",
                  arguments: {},
                  side_effect: true,
                  status: "denied",
                  result: null,
                  error: "The requester lacks report:create.",
                  started_at: "2026-12-06T10:00:05Z",
                  completed_at: "2026-12-06T10:00:05Z",
                },
              ],
            })
          : detail("RUNNING"),
      streams: [
        () => {
          finished = true;
          return sse([
            event("700-1", "created", { agent: "supervisor", version: 1, task: "Refunds?" }),
            event("700-2", "status", { from: "QUEUED", to: "RUNNING" }),
            event("701-3", "delegated", { child: CHILD, agent: "research", task: "Look it up" }),
            event("701-4", "created", { agent: "research", version: 2, task: "Look it up" }, CHILD),
            event(
              "702-5",
              "tool_call",
              { tool: "knowledge_search", arguments: { query: "refund" } },
              CHILD,
            ),
            ": keep-alive\n\n",
            event("703-6", "tool_result", {
              tool: "create_report",
              status: "denied",
              error: "Not allowed.",
            }),
            event("704-7", "final_answer", { content: "Refunds take 14 days." }),
            event("704-8", "status", { from: "RUNNING", to: "COMPLETED" }),
            'event: end\ndata: {"status": "COMPLETED"}\n\n',
          ]);
        },
      ],
    });

    const timeline = await screen.findByRole("region", { name: "Execution timeline" });
    await waitFor(() => expect(within(timeline).getAllByTestId("timeline-event")).toHaveLength(8));
    expect(within(timeline).getByText("Timeline ended · Completed")).toBeInTheDocument();
    expect(within(timeline).getByText(/Delegated to/)).toBeInTheDocument();
    // Sub-agent events are labelled with the sub-agent's key, learned from its "created" event.
    const subAgentCall = within(timeline)
      .getAllByTestId("timeline-event")
      .find((item) => item.dataset.type === "tool_call");
    expect(subAgentCall).toBeDefined();
    expect(within(subAgentCall as HTMLElement).getByText("research")).toBeInTheDocument();
    expect(within(timeline).getByText("Not allowed.")).toBeInTheDocument();

    // The end of the stream refreshes the stored execution.
    expect(await screen.findByTestId("execution-output")).toHaveTextContent(
      "Refunds take 14 days.",
    );
    expect(screen.getAllByTestId("execution-status")[0]).toHaveTextContent("Completed");
    expect(screen.getByRole("list", { name: "Sub-agent executions" })).toHaveTextContent(
      "research",
    );
    expect(screen.getByText("The requester lacks report:create.")).toBeInTheDocument();
    const skills = screen.getByRole("list", { name: "Skills used" });
    expect(skills).toHaveTextContent("refund-answers");
    expect(skills).toHaveTextContent("cdcdcdcdcdcd");
    expect(skills).toHaveTextContent("asks for Knowledge search");
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });

  it("shows the failure, retries, and resumes the timeline after the last event", async () => {
    let status: ExecutionStatus = "FAILED";
    const { calls, fetchSpy } = renderPage({
      details: () =>
        status === "FAILED"
          ? detail("FAILED", {
              error_code: "no_eligible_model",
              error_message: "No model is available for this workspace.",
              completed_at: "2026-12-06T10:00:03Z",
            })
          : detail("QUEUED"),
      streams: [
        () =>
          sse([
            event("900-1", "created", { agent: "supervisor", version: 1, task: "Refunds?" }),
            event("900-2", "status", {
              from: "RUNNING",
              to: "FAILED",
              code: "no_eligible_model",
              message: "No model is available for this workspace.",
            }),
            'event: end\ndata: {"status": "FAILED"}\n\n',
          ]),
        () => sse([event("950-3", "status", { from: "FAILED", to: "QUEUED" })]),
      ],
      onPost: (url) => {
        if (url === `/api/v1/agents/executions/${ID}/retry`) {
          status = "QUEUED";
          return jsonResponse(detail("QUEUED"));
        }
        return problemResponse(409, { code: "invalid_transition", detail: "Not now." });
      },
    });

    expect(await screen.findByTestId("execution-error")).toHaveTextContent("no_eligible_model");
    const timeline = screen.getByRole("region", { name: "Execution timeline" });
    await waitFor(() =>
      expect(within(timeline).getByText("Timeline ended · Failed")).toBeInTheDocument(),
    );
    expect(screen.queryByRole("button", { name: /pause/i })).not.toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole("button", { name: /retry/i }));
    await waitFor(() => expect(calls).toContain(`POST /api/v1/agents/executions/${ID}/retry`));
    await waitFor(() => expect(within(timeline).getAllByTestId("timeline-event")).toHaveLength(3));
    const streamCalls = fetchSpy.mock.calls.filter(([url]) => urlOf(url).endsWith("/stream"));
    expect(streamCalls).toHaveLength(2);
    // The reconnection resumes after the last event, sending its opaque id back verbatim.
    expect(requestHeader(streamCalls[0]?.[1], "Last-Event-ID")).toBeUndefined();
    expect(requestHeader(streamCalls[1]?.[1], "Last-Event-ID")).toBe("900-2");
    expect(await screen.findByRole("button", { name: /pause/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /cancel/i })).toBeInTheDocument();
  });
});
