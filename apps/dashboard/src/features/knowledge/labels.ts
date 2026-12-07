/** Labels, defaults, and client-side checks for the knowledge pages (mirroring the knowledge engine). */

import type { ChunkingStrategy, VersionStatus } from "@/lib/api/knowledge";

export interface StrategyOption {
  value: ChunkingStrategy;
  label: string;
  description: string;
  unit: "characters" | "tokens";
  defaultSize: number;
  defaultOverlap: number;
  min: number;
  max: number;
}

/** Defaults and limits from `nexus_knowledge.chunking` (DEFAULTS, SIZE_LIMITS). */
export const STRATEGIES: StrategyOption[] = [
  {
    value: "recursive",
    label: "Recursive",
    description: "Splits at paragraphs, then lines, sentences, and words. A good default.",
    unit: "characters",
    defaultSize: 800,
    defaultOverlap: 120,
    min: 100,
    max: 8000,
  },
  {
    value: "markdown",
    label: "Markdown headings",
    description: "One chunk per heading section; long sections are split further.",
    unit: "characters",
    defaultSize: 1200,
    defaultOverlap: 0,
    min: 100,
    max: 8000,
  },
  {
    value: "token",
    label: "Tokens",
    description: "Windows of the embedding model's tokens, regardless of structure.",
    unit: "tokens",
    defaultSize: 200,
    defaultOverlap: 30,
    min: 16,
    max: 2048,
  },
  {
    value: "fixed",
    label: "Fixed size",
    description: "Windows of a fixed number of characters, ending at word boundaries.",
    unit: "characters",
    defaultSize: 800,
    defaultOverlap: 100,
    min: 100,
    max: 8000,
  },
  {
    value: "code",
    label: "Code-aware",
    description:
      "Source files split at function and class boundaries (Tree-sitter); other files by Markdown headings.",
    unit: "characters",
    defaultSize: 1500,
    defaultOverlap: 0,
    min: 200,
    max: 8000,
  },
  {
    value: "parent_child",
    label: "Parent-child",
    description:
      "Small child chunks are embedded and searched; the larger parent section around a match is the passage.",
    unit: "characters",
    defaultSize: 400,
    defaultOverlap: 50,
    min: 100,
    max: 4000,
  },
];

/** Parent-child parents: default and upper bound in characters; at least twice the child size. */
export const DEFAULT_PARENT_SIZE = 1600;
export const MAX_PARENT_SIZE = 16000;

export const STRATEGY_BY_VALUE = Object.fromEntries(
  STRATEGIES.map((option) => [option.value, option]),
) as Record<ChunkingStrategy, StrategyOption>;

/** `nexus_knowledge.extraction.EXTENSIONS`: documents and source files. */
export const ACCEPTED_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".md",
  ".markdown",
  ".txt",
  ".text",
  ".html",
  ".htm",
  ".csv",
  ".py",
  ".js",
  ".mjs",
  ".cjs",
  ".jsx",
  ".ts",
  ".mts",
  ".cts",
  ".tsx",
  ".java",
] as const;
/** Human-readable list of the accepted formats, for hints and empty states. */
export const ACCEPTED_FORMATS =
  "PDF, DOCX, Markdown, text, HTML, CSV, or source code (Python, JavaScript, TypeScript, Java)";
export const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.join(",");
/** `NEXUS_KNOWLEDGE_MAX_UPLOAD_BYTES` default; the server stays authoritative. */
export const MAX_UPLOAD_BYTES = 20 * 1_048_576;

/** A user-facing reason the file will be rejected, or null when it may be uploaded. */
export function validateFile(file: File): string | null {
  const name = file.name.toLowerCase();
  const dot = name.lastIndexOf(".");
  const extension = dot === -1 ? "" : name.slice(dot);
  if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(extension))
    return `Unsupported file type. Use ${ACCEPTED_EXTENSIONS.join(", ")}.`;
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return `Files are limited to ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1_048_576) return `${(bytes / 1024).toFixed(1).replace(/\.0$/, "")} KB`;
  return `${(bytes / 1_048_576).toFixed(1).replace(/\.0$/, "")} MB`;
}

export const STATUS_LABELS: Record<VersionStatus, string> = {
  pending: "Queued",
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
};

export const STAGE_LABELS: Record<string, string> = {
  queued: "Waiting for a worker",
  extracting: "Extracting text",
  chunking: "Chunking",
  embedding: "Embedding",
  indexing: "Indexing",
  ready: "Ready",
  failed: "Failed",
};

export const MEDIA_TYPE_LABELS: Record<string, string> = {
  "application/pdf": "PDF",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
  "text/markdown": "Markdown",
  "text/plain": "Text",
  "text/html": "HTML",
  "text/csv": "CSV",
  "text/x-python": "Python",
  "text/javascript": "JavaScript",
  "text/x-typescript": "TypeScript",
  "text/x-tsx": "TypeScript (TSX)",
  "text/x-java": "Java",
};

export function isInProgress(status: VersionStatus | undefined): boolean {
  return status === "pending" || status === "processing";
}

/** Split an answer into text and `[n]` markers that refer to a known citation number. */
export type AnswerSegment = { kind: "text"; text: string } | { kind: "citation"; number: number };

export function answerSegments(answer: string, known: ReadonlySet<number>): AnswerSegment[] {
  const segments: AnswerSegment[] = [];
  const pattern = /\[(\d{1,3})\]/g;
  let last = 0;
  for (const match of answer.matchAll(pattern)) {
    const number = Number(match[1]);
    if (!known.has(number)) continue;
    const index = match.index;
    if (index > last) segments.push({ kind: "text", text: answer.slice(last, index) });
    segments.push({ kind: "citation", number });
    last = index + match[0].length;
  }
  if (last < answer.length) segments.push({ kind: "text", text: answer.slice(last) });
  return segments;
}
