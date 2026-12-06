import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PlaygroundPage } from "@/features/playground/playground-page";
import type { InvocableModel } from "@/lib/api/gateway";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const echo: InvocableModel = {
  alias: "echo",
  display_name: "Deterministic echo (simulated)",
  provider_kind: "deterministic",
  provider_name: "Simulated",
  is_local: true,
  simulated: true,
  supports_streaming: true,
  supports_tools: true,
  supports_structured_output: true,
  context_window: 32768,
  max_output_tokens: 4096,
  cost_basis: "none",
  input_cost_per_million: "0",
  output_cost_per_million: "0",
  approved: true,
};

const route = {
  request_id: "6f1c0b8e-0000-4000-8000-000000000001",
  model: "echo",
  provider_kind: "deterministic",
  provider_name: "Simulated",
  simulated: true,
  fallback_from: null,
  route: [
    { model: "echo", provider_kind: "deterministic", outcome: "success", tries: 1, detail: null },
  ],
};

function usage(overrides: Record<string, unknown> = {}) {
  return {
    request_id: route.request_id,
    usage: { prompt_tokens: 12, completion_tokens: 4, total_tokens: 16, estimated: true },
    cost: { amount_usd: "0.00000000", basis: "none" },
    latency_ms: 85,
    time_to_first_token_ms: 20,
    status: "success",
    ...overrides,
  };
}

const sseEvent = (event: string, data: unknown) =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const sseChunk = (delta: Record<string, string>, finishReason: string | null = null) =>
  `data: ${JSON.stringify({
    id: "chatcmpl-1",
    object: "chat.completion.chunk",
    created: 1,
    model: "echo",
    choices: [{ index: 0, delta, finish_reason: finishReason }],
  })}\n\n`;

/** A gateway whose chat stream is fed by the test; aborting the request errors the stream like fetch. */
function mockGateway(chat?: (init: RequestInit) => Response) {
  const encoder = new TextEncoder();
  let source: ReadableStreamDefaultController<Uint8Array> | null = null;
  const requests: unknown[] = [];
  const fetchSpy = mockFetch((url, init) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`) {
      return jsonResponse({ ...testWorkspace, my_permissions: ["model:invoke", "workspace:read"] });
    }
    if (url === `/api/v1/llm/models?workspace_id=${WORKSPACE_ID}`) return jsonResponse([echo]);
    if (url === "/api/v1/llm/chat/completions" && init.method === "POST") {
      requests.push(jsonBody(init));
      if (chat) return chat(init);
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          source = controller;
        },
      });
      init.signal?.addEventListener("abort", () =>
        source?.error(new DOMException("The operation was aborted.", "AbortError")),
      );
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  return {
    fetchSpy,
    requests,
    push: (text: string) => source?.enqueue(encoder.encode(text)),
    close: () => source?.close(),
    waitForRequest: () => waitFor(() => expect(source).not.toBeNull()),
  };
}

async function sendMessage(text: string) {
  const user = userEvent.setup();
  renderOrgRoute(<PlaygroundPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/playground",
    initialPath: "/o/acme/w/default/playground",
    permissions: ["usage:read", "model:read"],
  });
  const input = await screen.findByLabelText("Message");
  await screen.findByText("Route automatically");
  await user.type(input, text);
  await user.click(screen.getByRole("button", { name: "Send" }));
  return user;
}

const answer = () => screen.getByRole("article", { name: "Assistant response" });

describe("PlaygroundPage streaming", () => {
  it("renders tokens as they arrive, then usage, cost basis, latency, and TTFT", async () => {
    const gateway = mockGateway();
    await sendMessage("Hello there");
    await gateway.waitForRequest();
    expect(gateway.requests[0]).toEqual({
      workspace_id: WORKSPACE_ID,
      routing: { strategy: "priority", local_only: false, approved_only: false },
      messages: [{ role: "user", content: "Hello there" }],
      max_tokens: 1024,
      stream: true,
    });

    gateway.push(sseEvent("nexus.route", route));
    gateway.push(sseChunk({ role: "assistant", content: "[Simulated] Hello" }));
    await waitFor(() =>
      expect(screen.getByTestId("assistant-content")).toHaveTextContent("[Simulated] Hello"),
    );
    expect(within(answer()).getByText("Simulated — no AI inference")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();

    gateway.push(sseChunk({ content: " world" }));
    await waitFor(() =>
      expect(screen.getByTestId("assistant-content")).toHaveTextContent("[Simulated] Hello world"),
    );
    expect(within(answer()).queryByText(/in ·/)).not.toBeInTheDocument();

    gateway.push(sseChunk({}, "stop"));
    gateway.push(sseEvent("nexus.usage", usage()));
    gateway.push("data: [DONE]\n\n");
    gateway.close();

    expect(await within(answer()).findByText("12 in · 4 out")).toBeInTheDocument();
    expect(within(answer()).getByText("Estimated")).toBeInTheDocument();
    expect(within(answer()).getByText("Not priced")).toBeInTheDocument();
    expect(within(answer()).getByText("85 ms")).toBeInTheDocument();
    expect(within(answer()).getByText("20 ms")).toBeInTheDocument();
    expect(within(answer()).getByText("Succeeded")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Send" })).toBeInTheDocument();
  });

  it("shows the reasoning indicator until content arrives, then reasoning tokens and warnings", async () => {
    const gateway = mockGateway();
    await sendMessage("Think first");
    await gateway.waitForRequest();
    gateway.push(sseEvent("nexus.route", { ...route, simulated: false }));
    gateway.push(sseEvent("nexus.reasoning", { status: "reasoning" }));
    expect(await screen.findByText(/Reasoning… the model is thinking/)).toBeInTheDocument();

    gateway.push(sseChunk({ role: "assistant", content: "Answer" }));
    await waitFor(() =>
      expect(screen.queryByText(/Reasoning… the model is thinking/)).not.toBeInTheDocument(),
    );
    const warning =
      "The model used the whole max_tokens budget for hidden reasoning and produced no answer.";
    gateway.push(
      sseEvent(
        "nexus.usage",
        usage({
          usage: {
            prompt_tokens: 10,
            completion_tokens: 40,
            total_tokens: 50,
            reasoning_tokens: 30,
            estimated: false,
          },
          warnings: [warning],
        }),
      ),
    );
    gateway.push("data: [DONE]\n\n");
    expect(await within(answer()).findByText(warning)).toBeInTheDocument();
    expect(within(answer()).getByText("10 in · 40 out (incl. 30 reasoning)")).toBeInTheDocument();
    expect(within(answer()).queryByText("Estimated")).not.toBeInTheDocument();
  });

  it("keeps the partial answer and explains an error event sent mid-stream", async () => {
    const gateway = mockGateway();
    await sendMessage("Break please");
    await gateway.waitForRequest();
    gateway.push(sseEvent("nexus.route", route));
    gateway.push(sseChunk({ role: "assistant", content: "Partial answer" }));
    gateway.push(
      sseEvent("error", {
        code: "provider_unavailable",
        detail: "The stream was interrupted: Simulated provider outage.",
      }),
    );
    gateway.push(sseEvent("nexus.usage", usage({ status: "error" })));
    gateway.push("data: [DONE]\n\n");
    gateway.close();

    expect(await within(answer()).findByText("The response was interrupted")).toBeInTheDocument();
    expect(
      within(answer()).getByText("The stream was interrupted: Simulated provider outage."),
    ).toBeInTheDocument();
    expect(within(answer()).getByText("provider_unavailable")).toBeInTheDocument();
    expect(screen.getByTestId("assistant-content")).toHaveTextContent("Partial answer");
  });

  it("stops the stream when the user presses Stop", async () => {
    const gateway = mockGateway();
    const user = await sendMessage("Long answer please");
    await gateway.waitForRequest();
    gateway.push(sseEvent("nexus.route", route));
    gateway.push(sseChunk({ role: "assistant", content: "Once upon" }));
    await waitFor(() =>
      expect(screen.getByTestId("assistant-content")).toHaveTextContent("Once upon"),
    );

    await user.click(screen.getByRole("button", { name: "Stop" }));

    expect(await within(answer()).findByText(/^Stopped\./)).toBeInTheDocument();
    expect(screen.getByTestId("assistant-content")).toHaveTextContent("Once upon");
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
    const chatCall = gateway.fetchSpy.mock.calls.find(
      ([url]) => url === "/api/v1/llm/chat/completions",
    );
    expect(chatCall?.[1]?.signal?.aborted).toBe(true);
  });
});

describe("PlaygroundPage problems", () => {
  it("explains an exhausted budget (402) with the remaining amount", async () => {
    mockGateway(() =>
      problemResponse(402, {
        code: "budget_exceeded",
        title: "Payment Required",
        detail:
          "The monthly organization budget does not cover this request (available 0.000100 USD, estimated 0.004000 USD).",
        budget_id: "b-1",
        budget_scope: "organization",
        available_usd: "0.00010000",
        estimated_usd: "0.00400000",
      }),
    );
    await sendMessage("Spend money");

    expect(await screen.findByText("The organization budget is used up")).toBeInTheDocument();
    expect(screen.getByText("402 · budget_exceeded")).toBeInTheDocument();
    expect(screen.getByText("$0.0001")).toBeInTheDocument();
    expect(screen.getByText("$0.004")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review budgets" })).toHaveAttribute(
      "href",
      "/o/acme/llm-usage",
    );
  });

  it("explains a data classification violation (403)", async () => {
    mockGateway(() =>
      problemResponse(403, {
        code: "data_classification_violation",
        title: "Forbidden",
        detail: "Model 'gpt' uses a provider that is not authorized for internal data.",
        correlation_id: "req-123",
      }),
    );
    await sendMessage("Secret data");

    expect(await screen.findByText("Blocked by data classification")).toBeInTheDocument();
    expect(
      screen.getByText("Model 'gpt' uses a provider that is not authorized for internal data."),
    ).toBeInTheDocument();
    expect(screen.getByText(/This workspace holds Internal data/)).toBeInTheDocument();
    expect(screen.getByText("Reference: req-123")).toBeInTheDocument();
  });

  it("lists route attempts when every provider failed (503)", async () => {
    mockGateway(() =>
      problemResponse(503, {
        code: "providers_unavailable",
        title: "Service Unavailable",
        detail:
          "Every eligible model is temporarily unavailable (open circuit or local rate limit).",
        route: [
          {
            model: "echo",
            provider_kind: "deterministic",
            outcome: "circuit_open",
            tries: 0,
            detail: "Circuit open; retry in 25 s.",
          },
        ],
      }),
    );
    await sendMessage("Anyone there?");

    expect(
      await screen.findByText("All eligible models are temporarily unavailable"),
    ).toBeInTheDocument();
    const attempts = screen.getByRole("list", { name: "Route attempts" });
    expect(within(attempts).getByText("Skipped: circuit open")).toBeInTheDocument();
    expect(within(attempts).getByText("Circuit open; retry in 25 s.")).toBeInTheDocument();
  });
});
