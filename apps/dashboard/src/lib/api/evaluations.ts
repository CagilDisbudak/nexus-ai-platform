/** RAG evaluation API of the knowledge engine (`/api/v1/knowledge/evaluations`, ADR-0035). */
import { apiRequest, apiStream } from "@/lib/api/client";
import type { AnswerModel, AnswerMode, RetrievalStrategy } from "@/lib/api/knowledge";

const base = "/api/v1/knowledge/evaluations";

export type RunStatus = "queued" | "running" | "completed" | "failed" | "cancelled";

export interface Dataset {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  source: "manual" | "import" | "sample";
  item_count: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface DatasetItem {
  id: string;
  dataset_id: string;
  position: number;
  question: string;
  expected_answer: string;
  relevant_documents: string[];
  expected_evidence: string[];
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface SampleResult {
  knowledge_base_id: string;
  knowledge_base_name: string;
  knowledge_base_created: boolean;
  documents: { document_id: string; filename: string; status: string; deduplicated: boolean }[];
  dataset: Dataset;
  dataset_created: boolean;
}

export interface MetricStat {
  mean: number | null;
  defined: number;
}

export const DETERMINISTIC_METRICS = [
  "precision_at_k",
  "recall_at_k",
  "mrr",
  "ndcg_at_k",
  "evidence_recall",
  "citation_correctness",
] as const;
export const JUDGE_METRICS = ["answer_relevance", "faithfulness", "context_relevance"] as const;
export type DeterministicMetric = (typeof DETERMINISTIC_METRICS)[number];
export type JudgeMetric = (typeof JUDGE_METRICS)[number];

export interface StrategySummary {
  strategy: RetrievalStrategy;
  label: string;
  results: number;
  ok: number;
  errors: number;
  error_codes: Record<string, number>;
  answers: Record<string, number>;
  metrics: Record<DeterministicMetric, MetricStat>;
  judge: {
    method: "llm_as_a_judge";
    models: string[];
    simulated: boolean;
    judged: number;
    unusable: number;
    metrics: Record<JudgeMetric, MetricStat>;
    model_calls: number;
    prompt_tokens: number;
    completion_tokens: number;
    cost_usd: string;
  } | null;
  latency_ms: { p50: number | null; p95: number | null };
  retrieval_latency_ms: { p50: number | null; p95: number | null };
  model_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_usd: string;
}

export interface EvaluationRun {
  id: string;
  workspace_id: string;
  dataset_id: string;
  dataset_name: string;
  name: string;
  status: RunStatus;
  knowledge_base_ids: string[];
  strategies: RetrievalStrategy[];
  config: {
    top_k: number;
    score_threshold: number | null;
    rerank: boolean;
    candidates: number;
    query_variants: number;
    mode: AnswerMode;
    model: string | null;
    judge_model: string | null;
    max_tokens: number;
    embedding_simulated: boolean;
  };
  progress: {
    completed: number;
    failed: number;
    total: number;
    percent: number;
    by_strategy: { strategy: RetrievalStrategy; completed: number; errors: number }[];
  };
  summary: { strategies: StrategySummary[] } | null;
  warnings: string[];
  error: { code: string; detail: string } | null;
  created_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface RankedPassage {
  rank: number;
  chunk_id: string;
  document_id: string;
  document_title: string;
  filename: string;
  section: string | null;
  page: number | null;
  score: number;
  scores: Record<string, number>;
  relevant: boolean;
  text: string;
  matched_text: string | null;
}

export interface EvaluationResult {
  id: string;
  item_id: string;
  position: number;
  strategy: RetrievalStrategy;
  status: "ok" | "error";
  question: string;
  expected: {
    expected_answer: string;
    relevant_documents: string[];
    expected_evidence: string[];
    metadata: Record<string, unknown>;
  };
  ranked: RankedPassage[];
  answer_status: "answered" | "insufficient_evidence" | null;
  answer: string | null;
  citations: { number: number; chunk_id: string; document_id: string; filename: string }[];
  answer_model: AnswerModel | null;
  metrics: Record<DeterministicMetric, number | null> & { k: number | null };
  judge: {
    model: string | null;
    requested_model: string;
    simulated: boolean;
    metrics: Record<JudgeMetric, number | null>;
    warnings: string[];
  } | null;
  latency_ms: number;
  retrieval_latency_ms: number;
  model_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  usage_simulated: boolean;
  error: { code: string; detail: string } | null;
}

export interface RunInput {
  workspace_id: string;
  dataset_id: string;
  knowledge_base_ids: string[];
  strategies: RetrievalStrategy[];
  name?: string;
  top_k?: number;
  score_threshold?: number;
  rerank?: boolean;
  mode?: AnswerMode;
  model?: string;
  judge_model?: string;
}

interface Page<T> {
  count: number;
  results: T[];
}

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value !== undefined && value !== "") search.set(key, String(value));
  const text = search.toString();
  return text ? `?${text}` : "";
}

/** Download an export through the authenticated client (the access token stays in memory). */
async function download(runId: string, format: "json" | "csv"): Promise<void> {
  const response = await apiStream(`${base}/runs/${runId}/export${query({ format })}`, {
    accept: format === "csv" ? "text/csv" : "application/json",
  });
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = `evaluation-run-${runId}.${format}`;
  link.click();
  URL.revokeObjectURL(url);
}

export const evaluationsApi = {
  datasets: (workspaceId: string) =>
    apiRequest<Page<Dataset>>(
      `${base}/datasets${query({ workspace_id: workspaceId, limit: 200 })}`,
    ),
  items: (datasetId: string) =>
    apiRequest<Page<DatasetItem>>(`${base}/datasets/${datasetId}/items${query({ limit: 500 })}`),
  importDataset: (workspaceId: string, name: string, file: File) => {
    const form = new FormData();
    form.append("workspace_id", workspaceId);
    form.append("name", name);
    form.append("file", file, file.name);
    return apiRequest<{ dataset: Dataset; imported: number }>(`${base}/datasets/import`, {
      method: "POST",
      body: form,
    });
  },
  deleteDataset: (datasetId: string) =>
    apiRequest<void>(`${base}/datasets/${datasetId}`, { method: "DELETE" }),
  installSample: (workspaceId: string) =>
    apiRequest<SampleResult>(`${base}/samples/banking-policies`, {
      method: "POST",
      body: { workspace_id: workspaceId },
    }),
  runs: (workspaceId: string) =>
    apiRequest<Page<EvaluationRun>>(
      `${base}/runs${query({ workspace_id: workspaceId, limit: 100 })}`,
    ),
  run: (runId: string) => apiRequest<EvaluationRun>(`${base}/runs/${runId}`),
  createRun: (body: RunInput) =>
    apiRequest<EvaluationRun>(`${base}/runs`, { method: "POST", body }),
  results: (runId: string, strategy?: string) =>
    apiRequest<Page<EvaluationResult>>(
      `${base}/runs/${runId}/results${query({ strategy, limit: 500 })}`,
    ),
  cancel: (runId: string) =>
    apiRequest<EvaluationRun>(`${base}/runs/${runId}/cancel`, { method: "POST" }),
  resume: (runId: string) =>
    apiRequest<EvaluationRun>(`${base}/runs/${runId}/resume`, { method: "POST" }),
  deleteRun: (runId: string) => apiRequest<void>(`${base}/runs/${runId}`, { method: "DELETE" }),
  download,
};

export const evaluationKeys = {
  datasets: (workspaceId: string) => ["workspaces", workspaceId, "evaluation-datasets"] as const,
  items: (datasetId: string) => ["evaluation-datasets", datasetId, "items"] as const,
  runs: (workspaceId: string) => ["workspaces", workspaceId, "evaluation-runs"] as const,
  run: (runId: string) => ["evaluation-runs", runId] as const,
  results: (runId: string, strategy: string) =>
    ["evaluation-runs", runId, "results", strategy] as const,
};
