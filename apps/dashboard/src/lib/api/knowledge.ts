/** Types and calls for the knowledge engine (contract: docs/api/openapi/knowledge-engine.json). */

import { apiRequest } from "@/lib/api/client";
import type { ISODateTime, UUID } from "@/lib/api/types";
import type { ReasoningEffort } from "@/lib/api/gateway";

export type ChunkingStrategy = "fixed" | "recursive" | "token" | "markdown";
export type VersionStatus = "pending" | "processing" | "ready" | "failed";
export type AnswerMode = "generative" | "extractive";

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
}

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
  score: number;
}

export interface QueryResponse {
  status: "answered" | "insufficient_evidence";
  mode: AnswerMode;
  answer: string | null;
  citations: Citation[];
  sources: Citation[];
  model: { alias: string; provider_kind: string; simulated: boolean } | null;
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
  };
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
};
