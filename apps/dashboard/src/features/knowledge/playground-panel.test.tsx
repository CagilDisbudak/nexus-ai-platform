import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { KnowledgePage } from "@/features/knowledge/knowledge-page";
import type {
  Citation,
  PlaygroundResponse,
  StrategyInfo,
  StrategyUsage,
} from "@/lib/api/knowledge";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch } from "@/test/utils";

const strategies: StrategyInfo[] = [
  {
    key: "classic",
    label: "Classic",
    description: "Dense vector search.",
    uses_model: false,
    requires: null,
    available: true,
    unavailable_reason: null,
  },
  {
    key: "rerank",
    label: "Reranking",
    description: "Cross-encoder.",
    uses_model: false,
    requires: null,
    available: true,
    unavailable_reason: null,
  },
  {
    key: "hybrid",
    label: "Hybrid",
    description: "BM25 and dense.",
    uses_model: false,
    requires: "lexical",
    available: false,
    unavailable_reason:
      "Hybrid retrieval needs the Elasticsearch lexical index (enterprise profile).",
  },
  {
    key: "self_rag",
    label: "Self-RAG-inspired",
    description: "Not the trained Self-RAG model.",
    uses_model: true,
    requires: null,
    available: true,
    unavailable_reason: null,
  },
];

const source: Citation = {
  number: 1,
  chunk_id: "0193b7c2-0000-7000-8000-0000000000c1",
  chunk_index: 0,
  document_id: "0193b7c2-0000-7000-8000-0000000000d1",
  document_title: "Limits",
  filename: "limits.md",
  version_id: "0193b7c2-0000-7000-8000-0000000000e1",
  version_number: 1,
  knowledge_base_id: "0193b7c2-0000-7000-8000-00000000c0de",
  section: "Transaction limits > Approvals",
  page: null,
  source_url: null,
  passage: "Limit increases need approval by the Chief Risk Officer.",
  matched_passage: "approval by the Chief Risk Officer",
  score: 2.71,
  scores: { dense: 0.61, rerank: 2.71 },
};

const usage = (calls = 0): StrategyUsage => ({
  model_calls: calls,
  prompt_tokens: calls * 120,
  completion_tokens: calls * 10,
  cost_usd: calls ? "0.00002" : "0",
  cost_basis: calls ? "operational_estimate" : "none",
  simulated: false,
  models: calls ? ["qwen-local"] : [],
});

const response: PlaygroundResponse = {
  question: "Who approves limit increases?",
  mode: "extractive",
  top_k: 5,
  rerank: false,
  knowledge_base_ids: [],
  embedding_simulated: false,
  latency_ms: 320,
  results: [
    {
      strategy: "rerank",
      label: "Reranking",
      status: "answered",
      answer: "Limit increases need approval by the Chief Risk Officer. [1]",
      citations: [source],
      sources: [source],
      steps: [
        {
          name: "dense_search",
          detail: { query: "Who approves limit increases?", hits: 12 },
          latency_ms: 40,
        },
        {
          name: "rerank",
          detail: { model: "Xenova/ms-marco-MiniLM-L-6-v2", candidates: 12, simulated: false },
          latency_ms: 210,
        },
      ],
      model: null,
      retrieval_usage: usage(),
      answer_usage: usage(),
      usage: usage(),
      retrieval_latency_ms: 250,
      latency_ms: 260,
      warnings: [],
      error: null,
    },
    {
      strategy: "hybrid",
      label: "Hybrid",
      status: "unavailable",
      answer: null,
      citations: [],
      sources: [],
      steps: [],
      model: null,
      retrieval_usage: usage(),
      answer_usage: usage(),
      usage: usage(),
      retrieval_latency_ms: 0,
      latency_ms: 1,
      warnings: [],
      error: {
        code: "strategy_unavailable",
        detail: "Hybrid retrieval needs the Elasticsearch lexical index (enterprise profile).",
      },
    },
  ],
};

function render(permissions: string[]) {
  const requests: unknown[] = [];
  mockFetch((url, init) => {
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: permissions });
    if (url === `/api/v1/knowledge/bases?workspace_id=${WORKSPACE_ID}`) return jsonResponse([]);
    if (url === `/api/v1/knowledge/strategies?workspace_id=${WORKSPACE_ID}`)
      return jsonResponse(strategies);
    if (url === "/api/v1/knowledge/playground") {
      requests.push(jsonBody(init));
      return jsonResponse(response);
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<KnowledgePage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/knowledge",
    initialPath: "/o/acme/w/default/knowledge?tab=compare",
    permissions: [],
  });
  return requests;
}

describe("RAG Playground", () => {
  it("compares the selected strategies and shows passages, steps, latency, and cost side by side", async () => {
    const requests = render(["knowledge:query", "knowledge:read"]);
    const user = userEvent.setup();
    expect(await screen.findByText("Compare retrieval strategies")).toBeInTheDocument();
    // Unavailable and model-based strategies explain why they cannot be chosen.
    expect(await screen.findByLabelText("Hybrid")).toBeDisabled();
    expect(screen.getByText(/needs the Elasticsearch lexical index/)).toBeInTheDocument();
    expect(screen.getByLabelText("Self-RAG-inspired")).toBeDisabled();
    expect(screen.getByText(/needs the model:invoke permission/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Question"), "Who approves limit increases?");
    await user.click(screen.getByLabelText("Classic"));
    await user.click(screen.getByRole("button", { name: /Compare 1 strategy/ }));
    expect(requests[0]).toEqual({
      workspace_id: WORKSPACE_ID,
      question: "Who approves limit increases?",
      strategies: ["rerank"],
      mode: "extractive",
      top_k: 5,
      rerank: false,
    });

    const rerank = await screen.findByTestId("strategy-rerank");
    expect(within(rerank).getByText("Answered")).toBeInTheDocument();
    expect(within(rerank).getByText(/260 ms total · 250 ms retrieval/)).toBeInTheDocument();
    expect(within(rerank).getByText("limits.md", { exact: false })).toBeInTheDocument();
    expect(within(rerank).getByText("Rerank")).toBeInTheDocument();
    const hybrid = screen.getByTestId("strategy-hybrid");
    expect(within(hybrid).getByText("Unavailable")).toBeInTheDocument();
    expect(within(hybrid).getByRole("note")).toHaveTextContent("enterprise profile");
    expect(within(screen.getByTestId("comparison-rerank")).getByText("1")).toBeInTheDocument();
  });

  it("asks for at least one strategy", async () => {
    render(["knowledge:query"]);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Question"), "x");
    await user.click(await screen.findByLabelText("Classic"));
    await user.click(screen.getByLabelText("Reranking"));
    await user.click(screen.getByRole("button", { name: /Compare 0 strategies/ }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one strategy.");
  });
});
