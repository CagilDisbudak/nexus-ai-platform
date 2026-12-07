import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { EvaluationsPage } from "@/features/evaluations/evaluations-page";
import { EvaluationRunPage } from "@/features/evaluations/run-page";
import type { EvaluationResult, EvaluationRun, StrategySummary } from "@/lib/api/evaluations";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch } from "@/test/utils";

const RUN_ID = "0193b7c2-0000-7000-8000-00000000a001";
const DATASET_ID = "0193b7c2-0000-7000-8000-00000000d001";
const KB_ID = "0193b7c2-0000-7000-8000-00000000c0de";

const stat = (mean: number | null, defined = 27) => ({ mean, defined });
function summary(strategy: "classic" | "rerank", label: string, recall: number): StrategySummary {
  return {
    strategy,
    label,
    results: 30,
    ok: 30,
    errors: 0,
    error_codes: {},
    answers: { answered: 27, insufficient_evidence: 3 },
    metrics: {
      precision_at_k: stat(0.24),
      recall_at_k: stat(recall),
      mrr: stat(0.8),
      ndcg_at_k: stat(0.75),
      evidence_recall: stat(0.6),
      citation_correctness: stat(0.9),
    },
    judge:
      strategy === "rerank"
        ? {
            method: "llm_as_a_judge",
            models: ["qwen-local"],
            simulated: false,
            judged: 30,
            unusable: 0,
            metrics: {
              answer_relevance: stat(0.75, 30),
              faithfulness: stat(0.5, 30),
              context_relevance: stat(0.4, 30),
            },
            model_calls: 30,
            prompt_tokens: 3600,
            completion_tokens: 300,
            cost_usd: "0.00100000",
          }
        : null,
    latency_ms: { p50: 40, p95: 90 },
    retrieval_latency_ms: { p50: 35, p95: 80 },
    model_calls: 0,
    prompt_tokens: 0,
    completion_tokens: 0,
    total_tokens: 0,
    cost_usd: "0.00000000",
  };
}

const run: EvaluationRun = {
  id: RUN_ID,
  workspace_id: WORKSPACE_ID,
  dataset_id: DATASET_ID,
  dataset_name: "Banking policies benchmark (sample)",
  name: "Baseline",
  status: "completed",
  knowledge_base_ids: [KB_ID],
  strategies: ["classic", "rerank"],
  config: {
    top_k: 5,
    score_threshold: null,
    rerank: false,
    candidates: 20,
    query_variants: 3,
    mode: "extractive",
    model: null,
    judge_model: "qwen-local",
    max_tokens: 800,
    embedding_simulated: false,
  },
  progress: {
    completed: 60,
    failed: 0,
    total: 60,
    percent: 100,
    by_strategy: [
      { strategy: "classic", completed: 30, errors: 0 },
      { strategy: "rerank", completed: 30, errors: 0 },
    ],
  },
  summary: {
    strategies: [summary("classic", "Classic", 0.8), summary("rerank", "Reranking", 0.9)],
  },
  warnings: [],
  error: null,
  created_by: "u",
  created_at: "2026-12-07T10:00:00Z",
  started_at: "2026-12-07T10:00:01Z",
  finished_at: "2026-12-07T10:00:09Z",
};

const result: EvaluationResult = {
  id: "r1",
  item_id: "i1",
  position: 1,
  strategy: "classic",
  status: "ok",
  question: "What is the default daily limit?",
  expected: {
    expected_answer: "EUR 1,500",
    relevant_documents: ["transaction-limits-policy.md"],
    expected_evidence: ["1,500.00"],
    metadata: {},
  },
  ranked: [
    {
      rank: 1,
      chunk_id: "c1",
      document_id: "d1",
      document_title: "Limits",
      filename: "transaction-limits-policy.md",
      section: "Defaults",
      page: null,
      score: 0.71,
      scores: { dense: 0.71 },
      relevant: true,
      text: "The default daily limit is 1,500.00.",
      matched_text: null,
    },
  ],
  answer_status: "answered",
  answer: "The default daily limit is 1,500.00. [1]",
  citations: [],
  answer_model: null,
  metrics: {
    k: 5,
    precision_at_k: 0.2,
    recall_at_k: 1,
    mrr: 1,
    ndcg_at_k: 1,
    evidence_recall: 1,
    citation_correctness: null,
  },
  judge: null,
  latency_ms: 42,
  retrieval_latency_ms: 30,
  model_calls: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  cost_usd: "0.00000000",
  usage_simulated: false,
  error: null,
};

describe("Evaluations", () => {
  it("installs the sample, starts a run with the chosen strategies, and lists runs", async () => {
    const created: unknown[] = [];
    let datasets: unknown[] = [];
    mockFetch((url, init) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
        return jsonResponse({
          ...testWorkspace,
          my_permissions: [
            "evaluation:read",
            "evaluation:manage",
            "knowledge:read",
            "knowledge:query",
            "knowledge:manage",
          ],
        });
      if (url.startsWith("/api/v1/knowledge/evaluations/datasets?"))
        return jsonResponse({ count: datasets.length, results: datasets });
      if (url === "/api/v1/knowledge/evaluations/samples/banking-policies") {
        datasets = [
          {
            id: DATASET_ID,
            workspace_id: WORKSPACE_ID,
            name: "Banking policies benchmark (sample)",
            description: "",
            source: "sample",
            item_count: 30,
            created_by: "u",
            created_at: run.created_at,
            updated_at: run.created_at,
          },
        ];
        return jsonResponse({
          knowledge_base_id: KB_ID,
          knowledge_base_name: "Banking policies (sample)",
          knowledge_base_created: true,
          documents: new Array(10).fill({}),
          dataset: datasets[0],
          dataset_created: true,
        });
      }
      if (url.startsWith("/api/v1/knowledge/evaluations/runs?"))
        return jsonResponse({ count: 1, results: [run] });
      if (url === "/api/v1/knowledge/evaluations/runs") {
        created.push(jsonBody(init));
        return jsonResponse(run, 202);
      }
      if (url === `/api/v1/knowledge/bases?workspace_id=${WORKSPACE_ID}`)
        return jsonResponse([{ id: KB_ID, name: "Banking policies (sample)" }]);
      if (url === `/api/v1/knowledge/strategies?workspace_id=${WORKSPACE_ID}`)
        return jsonResponse([
          {
            key: "classic",
            label: "Classic",
            description: "",
            uses_model: false,
            requires: null,
            available: true,
            unavailable_reason: null,
          },
          {
            key: "rerank",
            label: "Reranking",
            description: "",
            uses_model: false,
            requires: null,
            available: true,
            unavailable_reason: null,
          },
          {
            key: "graph",
            label: "GraphRAG",
            description: "",
            uses_model: false,
            requires: "graph",
            available: true,
            unavailable_reason: null,
          },
        ]);
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<EvaluationsPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/evaluations",
      initialPath: "/o/acme/w/default/evaluations",
      permissions: [],
    });
    const user = userEvent.setup();
    expect(await screen.findByRole("link", { name: "Baseline" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Install the banking policies sample/ }));
    expect(await screen.findByText(/30 items/)).toBeInTheDocument();
    await user.click(await screen.findByLabelText("GraphRAG"));
    await user.click(screen.getByRole("button", { name: /Start run/ }));
    expect(created[0]).toEqual({
      workspace_id: WORKSPACE_ID,
      dataset_id: DATASET_ID,
      knowledge_base_ids: [KB_ID],
      strategies: ["classic", "rerank", "graph"],
      top_k: 5,
      mode: "extractive",
    });
  });

  it("shows the per-strategy summary, labeled judge metrics, and per-item results", async () => {
    mockFetch((url) => {
      if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
        return jsonResponse({
          ...testWorkspace,
          my_permissions: ["evaluation:read", "knowledge:read"],
        });
      if (url === `/api/v1/knowledge/evaluations/runs/${RUN_ID}`) return jsonResponse(run);
      if (url.startsWith(`/api/v1/knowledge/evaluations/runs/${RUN_ID}/results`))
        return jsonResponse({ count: 1, results: [result] });
      return jsonResponse({ detail: "unexpected" }, 404);
    });
    renderOrgRoute(<EvaluationRunPage />, {
      path: "/o/:orgSlug/w/:workspaceSlug/evaluations/runs/:runId",
      initialPath: `/o/acme/w/default/evaluations/runs/${RUN_ID}`,
      permissions: [],
    });
    const rerank = await screen.findByTestId("summary-rerank");
    expect(rerank).toHaveTextContent("0.900"); // recall@K mean from the API
    expect(screen.getByTestId("summary-classic")).toHaveTextContent("0.800");
    const judge = screen.getByRole("table", { name: "LLM-as-a-judge summary" });
    expect(within(judge).getByText("0.500")).toBeInTheDocument();
    expect(screen.getByText(/model opinions, not deterministic measurements/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel/ })).not.toBeInTheDocument(); // read-only
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: /What is the default daily limit/ }),
    );
    expect(screen.getByLabelText("relevant")).toBeInTheDocument();
    expect(
      screen.getByText(/Relevant documents: transaction-limits-policy.md/),
    ).toBeInTheDocument();
  });
});
