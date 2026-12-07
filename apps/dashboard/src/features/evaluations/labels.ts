import type { DeterministicMetric, JudgeMetric, RunStatus } from "@/lib/api/evaluations";

export const RUN_STATUS: Record<
  RunStatus,
  { label: string; variant: "success" | "warning" | "secondary" | "destructive" | "outline" }
> = {
  queued: { label: "Queued", variant: "outline" },
  running: { label: "Running", variant: "warning" },
  completed: { label: "Completed", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  cancelled: { label: "Cancelled", variant: "secondary" },
};

/** Labels and definitions as in the export's `metric_definitions` (`evaluation/scoring.py`). */
export const DETERMINISTIC_LABELS: Record<DeterministicMetric, { label: string; help: string }> = {
  precision_at_k: {
    label: "Precision@K",
    help: "Relevant documents among the documents of the top-K passages, divided by K.",
  },
  recall_at_k: { label: "Recall@K", help: "Share of the relevant documents found in the top K." },
  mrr: { label: "MRR", help: "Mean of 1 / rank of the first relevant document (0 when none)." },
  ndcg_at_k: {
    label: "NDCG@K",
    help: "Discounted cumulative gain with binary relevance, normalized.",
  },
  evidence_recall: {
    label: "Evidence recall",
    help: "Share of the expected evidence strings found in the top-K passages.",
  },
  citation_correctness: {
    label: "Citation correctness",
    help: "Share of the answer's citations that point to a relevant document or quote expected evidence.",
  },
};

export const JUDGE_LABELS: Record<JudgeMetric, { label: string; help: string }> = {
  answer_relevance: {
    label: "Answer relevance",
    help: "The judge model's 1–5 rating of how well the answer addresses the question, scaled to 0–1.",
  },
  faithfulness: {
    label: "Faithfulness",
    help: "Claims the judge model found supported by the cited passages, divided by all claims.",
  },
  context_relevance: {
    label: "Context relevance",
    help: "Retrieved passages the judge model found relevant, divided by all retrieved passages.",
  },
};

/** A metric value (0–1) with three decimals; undefined values (no labels) as an em dash. */
export function formatMetric(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : value.toFixed(3);
}
