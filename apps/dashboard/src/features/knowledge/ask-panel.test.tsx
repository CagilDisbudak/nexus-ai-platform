import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { KnowledgePage } from "@/features/knowledge/knowledge-page";
import type { Citation, QueryResponse } from "@/lib/api/knowledge";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const citation: Citation = {
  number: 1,
  chunk_id: "0193b7c2-0000-7000-8000-0000000000c1",
  chunk_index: 0,
  document_id: "0193b7c2-0000-7000-8000-0000000000d1",
  document_title: "Refund policy",
  filename: "refund-policy.md",
  version_id: "0193b7c2-0000-7000-8000-0000000000e1",
  version_number: 2,
  knowledge_base_id: "0193b7c2-0000-7000-8000-00000000c0de",
  section: "Customer refund policy",
  page: null,
  source_url: null,
  passage: "Refunds are issued within 14 days after the returned item arrives at our warehouse.",
  score: 0.7712,
};
const other: Citation = {
  ...citation,
  number: 2,
  chunk_id: "0193b7c2-0000-7000-8000-0000000000c2",
  passage: "Store credit is available immediately.",
  score: 0.51,
};

function response(overrides: Partial<QueryResponse> = {}): QueryResponse {
  return {
    status: "answered",
    mode: "generative",
    answer: "Refunds are issued within 14 days [1].",
    citations: [citation],
    sources: [citation, other],
    model: { alias: "qwen-local", provider_kind: "lm_studio", simulated: false },
    usage: {
      prompt_tokens: 210,
      completion_tokens: 18,
      cost_usd: "0.00005",
      cost_basis: "operational_estimate",
    },
    warnings: [],
    retrieval: {
      top_k: 5,
      score_threshold: null,
      strategy: "classic",
      rerank: false,
      steps: [],
      knowledge_base_ids: [],
      passages: 2,
      embedding_simulated: false,
      latency_ms: 42,
    },
    latency_ms: 1380,
    ...overrides,
  };
}

function renderAsk(permissions: string[], answer: () => Response) {
  const queries: unknown[] = [];
  mockFetch((url, init) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: permissions });
    if (url === `/api/v1/knowledge/bases?workspace_id=${WORKSPACE_ID}`) return jsonResponse([]);
    if (url === `/api/v1/llm/models?workspace_id=${WORKSPACE_ID}`) return jsonResponse([]);
    if (url === "/api/v1/knowledge/query") {
      queries.push(jsonBody(init));
      return answer();
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<KnowledgePage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/knowledge",
    initialPath: "/o/acme/w/default/knowledge?tab=ask",
    permissions: [],
  });
  return queries;
}

async function ask(question: string) {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Question"), question);
  await user.click(screen.getByRole("button", { name: "Ask" }));
  return user;
}

describe("Ask panel", () => {
  it("renders the answer with clickable citation markers, citations, sources, and costs", async () => {
    const queries = renderAsk(["knowledge:query", "model:invoke"], () => jsonResponse(response()));
    const user = await ask("How long do refunds take?");
    const answer = await screen.findByRole("article", { name: "Knowledge answer" });
    expect(queries[0]).toEqual({
      workspace_id: WORKSPACE_ID,
      question: "How long do refunds take?",
      mode: "generative",
      top_k: 5,
    });
    expect(within(answer).getByTestId("knowledge-answer")).toHaveTextContent(
      "Refunds are issued within 14 days 1.",
    );
    const card = within(answer).getByTestId("citation-1");
    expect(card).toHaveTextContent("Refund policy");
    expect(card).toHaveTextContent("Customer refund policy");
    expect(card).toHaveTextContent("version 2");
    expect(card).toHaveTextContent("within 14 days");
    expect(within(answer).getByText("Operational estimate")).toBeInTheDocument();
    expect(within(answer).getByText("qwen-local")).toBeInTheDocument();

    await user.click(within(answer).getByRole("button", { name: "Source 1" }));
    expect(card).toHaveFocus();
    await user.click(within(answer).getByRole("button", { name: /All retrieved passages \(2\)/ }));
    expect(within(answer).getByText("Store credit is available immediately.")).toBeInTheDocument();
  });

  it("shows invented-citation warnings and the simulated label", async () => {
    renderAsk(["knowledge:query", "model:invoke"], () =>
      jsonResponse(
        response({
          model: { alias: "echo-1", provider_kind: "deterministic", simulated: true },
          warnings: ["Removed citation markers that matched no source: [7]."],
        }),
      ),
    );
    await ask("refunds?");
    expect(
      await screen.findByText("Removed citation markers that matched no source: [7]."),
    ).toBeInTheDocument();
    expect(screen.getByText("Simulated — no AI inference")).toBeInTheDocument();
  });

  it("states insufficient evidence explicitly and uses extractive mode without model:invoke", async () => {
    const queries = renderAsk(["knowledge:query"], () =>
      jsonResponse(
        response({
          status: "insufficient_evidence",
          mode: "extractive",
          answer: null,
          citations: [],
          sources: [],
          model: null,
          usage: null,
          warnings: [
            "No passage in the selected knowledge bases is similar enough to the question.",
          ],
        }),
      ),
    );
    expect(await screen.findByRole("button", { name: /Generative/ })).toBeDisabled();
    await ask("Who won the football world cup in 2018?");
    expect(await screen.findByText("Not enough evidence to answer")).toBeInTheDocument();
    expect(screen.getByText(/similar enough to the question/)).toBeInTheDocument();
    expect(queries[0]).toMatchObject({ mode: "extractive" });
  });

  it("explains gateway problems such as an exhausted budget", async () => {
    renderAsk(["knowledge:query", "model:invoke"], () =>
      problemResponse(402, {
        code: "budget_exceeded",
        title: "Budget exceeded",
        detail: "The monthly budget is used up.",
      }),
    );
    await ask("refunds?");
    await waitFor(() =>
      expect(screen.getByText("The organization budget is used up")).toBeInTheDocument(),
    );
  });
});
