/** Types and calls for the knowledge engine (contract: docs/api/openapi/knowledge-engine.json). */

import { apiRequest } from "@/lib/api/client";
import type { ISODateTime, UUID } from "@/lib/api/types";
import type { CostBasis, ReasoningEffort } from "@/lib/api/gateway";

export type ChunkingStrategy =
  "fixed" | "recursive" | "token" | "markdown" | "code" | "parent_child";
export type VersionStatus = "pending" | "processing" | "ready" | "failed";
export type AnswerMode = "generative" | "extractive";
/** Retrieval strategies (RAG-006); `GET /strategies` says which can run in this deployment. */
export type RetrievalStrategy =
  | "classic"
  | "rerank"
  | "multi_query"
  | "rag_fusion"
  | "hybrid"
  | "self_rag"
  | "corrective"
  | "graph";

export interface KnowledgeBase {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  name: string;
  description: string;
  embedding: { backend: string; model: string; dimension: number; simulated: boolean };
  chunking: {
    strategy: ChunkingStrategy;
    size: number;
    overlap: number;
    unit: "characters" | "tokens";
    /** Parent-child chunking only: the parent passage size in characters. */
    parent_size: number | null;
  };
  score_threshold: number;
  document_count: number;
  ready_document_count: number;
  chunk_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface KnowledgeBaseInput {
  workspace_id: UUID;
  name: string;
  description?: string;
  chunking_strategy?: ChunkingStrategy;
  chunk_size?: number;
  chunk_overlap?: number;
  /** Parent-child strategy only (characters). */
  parent_chunk_size?: number;
  score_threshold?: number;
}

/** PATCH semantics: omitted fields keep their value. */
export interface KnowledgeBaseUpdate {
  name?: string;
  description?: string;
  score_threshold?: number;
}

export interface DocumentVersion {
  id: UUID;
  document_id: UUID;
  version_number: number;
  filename: string;
  media_type: string;
  size_bytes: number;
  content_hash: string;
  status: VersionStatus;
  stage: string;
  progress: number;
  attempts: number;
  chunk_count: number;
  character_count: number;
  page_count: number | null;
  error_code: string | null;
  error_message: string | null;
  created_at: ISODateTime;
  completed_at: ISODateTime | null;
}

export interface KnowledgeDocument {
  id: UUID;
  knowledge_base_id: UUID;
  workspace_id: UUID;
  title: string;
  current_version: DocumentVersion | null;
  latest_version: DocumentVersion | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface DocumentPage {
  count: number;
  results: KnowledgeDocument[];
}

export interface UploadResult {
  document: KnowledgeDocument;
  version: DocumentVersion;
  deduplicated: boolean;
}

export interface Chunk {
  id: UUID;
  chunk_index: number;
  section: string;
  page: number | null;
  text: string;
  token_count: number;
  start_offset: number;
  end_offset: number;
}

export interface ChunkPage {
  count: number;
  results: Chunk[];
}

export interface QueryRequest {
  workspace_id: UUID;
  question: string;
  knowledge_base_ids?: UUID[] | null;
  mode?: AnswerMode;
  top_k?: number;
  score_threshold?: number | null;
  model?: string | null;
  max_tokens?: number;
  reasoning_effort?: ReasoningEffort | null;
  /** Defaults to `classic`. */
  strategy?: RetrievalStrategy;
  /** Rerank the candidates with the cross-encoder (default false). */
  rerank?: boolean;
}

/** Scores behind a passage's rank by source — `dense`, `bm25`, `rrf`, `rerank`, `graph` — as its strategy used them. */
export type PassageScores = Record<string, number>;

export interface Citation {
  number: number;
  chunk_id: UUID;
  chunk_index: number;
  document_id: UUID;
  document_title: string;
  filename: string;
  version_id: UUID;
  version_number: number;
  knowledge_base_id: UUID;
  section: string | null;
  page: number | null;
  source_url: string | null;
  passage: string;
  /** Parent-child chunking: the child chunk that matched, inside this parent passage. */
  matched_passage?: string | null;
  score: number;
  scores?: PassageScores;
}

/** One intermediate step of a retrieval strategy; `detail` depends on the step. */
export interface StrategyStep {
  name: string;
  detail: Record<string, unknown>;
  latency_ms: number;
}

export interface AnswerModel {
  alias: string;
  provider_kind: string;
  simulated: boolean;
}

export interface QueryResponse {
  status: "answered" | "insufficient_evidence";
  mode: AnswerMode;
  answer: string | null;
  citations: Citation[];
  sources: Citation[];
  model: AnswerModel | null;
  usage: {
    prompt_tokens: number;
    completion_tokens: number;
    cost_usd: string;
    cost_basis: string;
  } | null;
  warnings: string[];
  retrieval: {
    top_k: number;
    score_threshold: number | null;
    knowledge_base_ids: UUID[];
    passages: number;
    embedding_simulated: boolean;
    latency_ms: number;
    strategy: RetrievalStrategy;
    rerank: boolean;
    steps: StrategyStep[];
  };
  latency_ms: number;
}

export interface StrategyInfo {
  key: RetrievalStrategy;
  label: string;
  description: string;
  uses_model: boolean;
  /** The enterprise index the strategy needs, if any. */
  requires: "lexical" | "graph" | null;
  available: boolean;
  unavailable_reason: string | null;
}

export interface PlaygroundRequest {
  workspace_id: UUID;
  question: string;
  knowledge_base_ids?: UUID[] | null;
  /** 1 to 8 strategies, run one after another. */
  strategies: RetrievalStrategy[];
  mode?: AnswerMode;
  top_k?: number;
  score_threshold?: number | null;
  rerank?: boolean;
  /** Hits retrieved before fusion, grading, or reranking (5–100). */
  candidates?: number;
  /** Model-written query variants for multi-query and RAG-Fusion (1–5). */
  query_variants?: number;
  model?: string | null;
  max_tokens?: number;
  reasoning_effort?: ReasoningEffort | null;
}

export interface StrategyUsage {
  model_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  /** Decimal string. */
  cost_usd: string;
  cost_basis: CostBasis;
  simulated: boolean;
  models: string[];
}

export type PlaygroundStatus = "answered" | "insufficient_evidence" | "unavailable" | "error";

export interface PlaygroundResult {
  strategy: RetrievalStrategy;
  label: string;
  status: PlaygroundStatus;
  answer: string | null;
  citations: Citation[];
  sources: Citation[];
  steps: StrategyStep[];
  model: AnswerModel | null;
  retrieval_usage: StrategyUsage;
  answer_usage: StrategyUsage;
  /** Retrieval and answer together. */
  usage: StrategyUsage;
  retrieval_latency_ms: number;
  latency_ms: number;
  warnings: string[];
  error: { code: string; detail: string } | null;
}

export interface PlaygroundResponse {
  question: string;
  mode: AnswerMode;
  top_k: number;
  rerank: boolean;
  knowledge_base_ids: UUID[];
  embedding_simulated: boolean;
  results: PlaygroundResult[];
  latency_ms: number;
}

export interface DocumentFilters {
  status?: VersionStatus;
  search?: string;
  limit?: number;
  offset?: number;
}

const base = "/api/v1/knowledge";

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

function fileForm(file: File, title?: string): FormData {
  const form = new FormData();
  form.append("file", file, file.name);
  if (title?.trim()) form.append("title", title.trim());
  return form;
}

export const knowledgeApi = {
  bases: (workspaceId: string) =>
    apiRequest<KnowledgeBase[]>(`${base}/bases${query({ workspace_id: workspaceId })}`),
  base: (knowledgeBaseId: string) => apiRequest<KnowledgeBase>(`${base}/bases/${knowledgeBaseId}`),
  createBase: (body: KnowledgeBaseInput) =>
    apiRequest<KnowledgeBase>(`${base}/bases`, { method: "POST", body }),
  updateBase: (knowledgeBaseId: string, body: KnowledgeBaseUpdate) =>
    apiRequest<KnowledgeBase>(`${base}/bases/${knowledgeBaseId}`, { method: "PATCH", body }),
  deleteBase: (knowledgeBaseId: string) =>
    apiRequest<void>(`${base}/bases/${knowledgeBaseId}`, { method: "DELETE" }),

  documents: (knowledgeBaseId: string, filters: DocumentFilters = {}) =>
    apiRequest<DocumentPage>(`${base}/bases/${knowledgeBaseId}/documents${query({ ...filters })}`),
  upload: (knowledgeBaseId: string, file: File, title?: string) =>
    apiRequest<UploadResult>(`${base}/bases/${knowledgeBaseId}/documents`, {
      method: "POST",
      body: fileForm(file, title),
    }),
  document: (documentId: string) =>
    apiRequest<KnowledgeDocument>(`${base}/documents/${documentId}`),
  deleteDocument: (documentId: string) =>
    apiRequest<void>(`${base}/documents/${documentId}`, { method: "DELETE" }),
  versions: (documentId: string) =>
    apiRequest<DocumentVersion[]>(`${base}/documents/${documentId}/versions`),
  uploadVersion: (documentId: string, file: File) =>
    apiRequest<UploadResult>(`${base}/documents/${documentId}/versions`, {
      method: "POST",
      body: fileForm(file),
    }),
  retry: (versionId: string) =>
    apiRequest<DocumentVersion>(`${base}/versions/${versionId}/retry`, { method: "POST" }),
  chunks: (versionId: string, params: { limit?: number; offset?: number } = {}) =>
    apiRequest<ChunkPage>(`${base}/versions/${versionId}/chunks${query({ ...params })}`),

  query: (body: QueryRequest, signal?: AbortSignal) =>
    apiRequest<QueryResponse>(`${base}/query`, { method: "POST", body, signal }),
  strategies: (workspaceId: string) =>
    apiRequest<StrategyInfo[]>(`${base}/strategies${query({ workspace_id: workspaceId })}`),
  playground: (body: PlaygroundRequest, signal?: AbortSignal) =>
    apiRequest<PlaygroundResponse>(`${base}/playground`, { method: "POST", body, signal }),
};

export const knowledgeKeys = {
  bases: (workspaceId: string) => ["workspaces", workspaceId, "knowledge-bases"] as const,
  base: (knowledgeBaseId: string) => ["knowledge-bases", knowledgeBaseId] as const,
  documentsRoot: (knowledgeBaseId: string) =>
    ["knowledge-bases", knowledgeBaseId, "documents"] as const,
  documents: (knowledgeBaseId: string, filters: DocumentFilters) =>
    ["knowledge-bases", knowledgeBaseId, "documents", filters] as const,
  document: (documentId: string) => ["knowledge-documents", documentId] as const,
  versions: (documentId: string) => ["knowledge-documents", documentId, "versions"] as const,
  chunks: (versionId: string, offset: number) =>
    ["knowledge-versions", versionId, "chunks", offset] as const,
  strategies: (workspaceId: string) => ["workspaces", workspaceId, "retrieval-strategies"] as const,
};
