/** Labels and display helpers for retrieval strategies, their steps, and the RAG Playground. */

import type {
  PassageScores,
  PlaygroundStatus,
  RetrievalStrategy,
  StrategyInfo,
  StrategyStep,
} from "@/lib/api/knowledge";

/** Strategies preselected in the playground: both run without a model or an enterprise index. */
export const DEFAULT_PLAYGROUND_STRATEGIES: readonly RetrievalStrategy[] = ["classic", "rerank"];

/** `PlaygroundRequest` limits in the knowledge engine (`nexus_knowledge.schemas`). */
export const PLAYGROUND_LIMITS = {
  strategies: 8,
  topK: [1, 20],
  candidates: [5, 100],
  queryVariants: [1, 5],
} as const;

export const PLAYGROUND_STATUS: Record<
  PlaygroundStatus,
  { label: string; variant: "success" | "warning" | "secondary" | "destructive" }
> = {
  answered: { label: "Answered", variant: "success" },
  insufficient_evidence: { label: "Insufficient evidence", variant: "warning" },
  unavailable: { label: "Unavailable", variant: "secondary" },
  error: { label: "Error", variant: "destructive" },
};

/** Why the caller cannot pick a strategy here, or null when it can run. */
export function strategyBlocker(info: StrategyInfo, canInvoke: boolean): string | null {
  if (!info.available)
    return info.unavailable_reason ?? "This strategy is not available in this deployment.";
  if (info.uses_model && !canInvoke)
    return "This strategy calls a language model, which needs the model:invoke permission in this workspace.";
  return null;
}

const STEP_LABELS: Record<string, string> = {
  dense_search: "Dense search",
  dense_search_rewritten: "Dense search (rewritten query)",
  lexical_search: "Keyword search",
  generate_queries: "Generated queries",
  merge: "Merge",
  fuse: "Fusion",
  rerank: "Rerank",
  grade_relevance: "Relevance grades",
  rewrite_query: "Rewritten query",
  evaluate_retrieval: "Retrieval evaluation",
  check_support: "Support check",
  graph_search: "Graph search",
};

const KEY_LABELS: Record<string, string> = {
  query: "Query",
  queries: "Queries",
  hits: "Hits",
  scoring: "Scoring",
  method: "Method",
  k: "RRF k",
  lists: "Ranked lists",
  chunks: "Chunks",
  model: "Model",
  simulated: "Simulated",
  candidates: "Candidates",
  relevant: "Relevant passages",
  not_relevant: "Not relevant",
  grades: "Grades",
  action: "Action",
  kept: "Kept",
  external_retrieval: "External retrieval",
  attempt: "Attempt",
  support: "Supported",
  unsupported: "Unsupported statements",
  matched_entities: "Matched entities",
  related_entities: "Related entities",
  error: "Error",
};

const VALUE_LABELS: Record<string, string> = {
  reciprocal_rank_fusion: "Reciprocal Rank Fusion",
  max_score: "Best score per chunk",
};

function humanize(name: string): string {
  const words = name.replace(/_/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : name;
}

export function stepLabel(name: string): string {
  return STEP_LABELS[name] ?? humanize(name);
}

function scalar(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number")
    return Number.isInteger(value) ? value.toLocaleString("en") : String(Number(value.toFixed(4)));
  if (typeof value === "string") return VALUE_LABELS[value] ?? value;
  return JSON.stringify(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function describeObject(value: Record<string, unknown>): string {
  // Grades are `{passage, grade}`: "Passage 2: correct".
  if ("passage" in value) {
    const rest = Object.entries(value).filter(([key]) => key !== "passage");
    return `Passage ${scalar(value.passage)}: ${rest.map(([, item]) => scalar(item)).join(", ")}`;
  }
  return Object.entries(value)
    .map(([key, item]) => `${KEY_LABELS[key] ?? humanize(key)} ${scalar(item)}`)
    .join(", ");
}

export type DetailValue = { kind: "text"; text: string } | { kind: "list"; items: string[] };

export interface DetailRow {
  key: string;
  label: string;
  value: DetailValue;
  /** The step failed or returned unusable output (`error`). */
  problem: boolean;
}

/**
 * A step's `detail` as label/value rows, in the engine's order. Lists of text (queries, entities, grades)
 * become lists; numbers, flags, and lists of passage numbers stay inline.
 */
export function describeDetail(detail: Record<string, unknown>): DetailRow[] {
  return Object.entries(detail).map(([key, raw]) => {
    let value: DetailValue;
    if (Array.isArray(raw)) {
      const items = raw as unknown[];
      if (items.length === 0) value = { kind: "text", text: "none" };
      else if (items.every((item) => typeof item === "number"))
        value = { kind: "text", text: items.map(scalar).join(", ") };
      else
        value = {
          kind: "list",
          items: items.map((item) => (isRecord(item) ? describeObject(item) : scalar(item))),
        };
    } else if (isRecord(raw)) {
      value = { kind: "text", text: describeObject(raw) };
    } else {
      value = { kind: "text", text: scalar(raw) };
    }
    return { key, label: KEY_LABELS[key] ?? humanize(key), value, problem: key === "error" };
  });
}

/** The engine's own report that a step used the deterministic test reranker. */
export function usedSimulatedReranker(steps: StrategyStep[]): boolean {
  return steps.some((step) => step.name === "rerank" && step.detail.simulated === true);
}

const SCORE_LABELS: Record<string, { label: string; hint: string }> = {
  dense: { label: "Dense", hint: "Cosine similarity of the question and passage embeddings" },
  bm25: { label: "BM25", hint: "Keyword relevance from the lexical index" },
  rrf: { label: "RRF", hint: "Reciprocal Rank Fusion score across the ranked lists" },
  rerank: { label: "Rerank", hint: "Cross-encoder relevance score" },
  graph: { label: "Graph", hint: "Relevance through the entity graph" },
};
const SCORE_ORDER = Object.keys(SCORE_LABELS);

/** Score entries with labels, known sources first in a stable order. */
export function scoreEntries(
  scores: PassageScores | undefined,
): { key: string; label: string; hint: string; value: number }[] {
  if (!scores) return [];
  const keys = Object.keys(scores).sort(
    (a, b) =>
      (SCORE_ORDER.includes(a) ? SCORE_ORDER.indexOf(a) : SCORE_ORDER.length) -
      (SCORE_ORDER.includes(b) ? SCORE_ORDER.indexOf(b) : SCORE_ORDER.length),
  );
  return keys.flatMap((key) => {
    const value = scores[key];
    if (typeof value !== "number") return [];
    const known = SCORE_LABELS[key];
    return [{ key, label: known?.label ?? key, hint: known?.hint ?? key, value }];
  });
}

export function formatScore(value: number): string {
  return value.toFixed(3);
}
