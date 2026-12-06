/**
 * Types and calls for code intelligence in the knowledge engine
 * (contract: docs/api/openapi/knowledge-engine.json, paths `/api/v1/knowledge/repositories…`).
 */

import { apiRequest } from "@/lib/api/client";
import type { ISODateTime, UUID } from "@/lib/api/types";

export type RepositoryVersionStatus = "pending" | "processing" | "ready" | "failed";
export type RepositorySourceType = "git" | "archive" | "sample";
export type GraphLevel = "file" | "symbol";
export type Provenance = "static" | "inferred";
export type SymbolKind = "module" | "class" | "function" | "method" | "endpoint" | "model" | "test";

/** Analysis statistics of a ready version (`nexus_knowledge.code.indexing`); absent while indexing. */
export interface RepositoryVersionStats {
  files?: number;
  /** Files per language. */
  languages?: Record<string, number>;
  /** Symbols per kind. */
  symbols?: Record<string, number>;
  /** Relationships per kind. */
  edges?: Record<string, number>;
  dependencies?: number;
  parse_errors?: number;
  /** Files left out of the snapshot, by reason. */
  skipped?: Record<string, number>;
  unresolved_calls?: number;
  search_chunks?: number;
  search_truncated?: boolean;
  deduplicated_from_version?: number;
  [key: string]: unknown;
}

export interface RepositoryVersion {
  id: UUID;
  repository_id: UUID;
  number: number;
  status: RepositoryVersionStatus;
  stage: string;
  progress: number;
  attempts: number;
  error_code: string | null;
  error_message: string | null;
  commit_sha: string | null;
  content_hash: string | null;
  snapshot_bytes: number | null;
  /** Set when this snapshot was identical to an earlier version, whose analysis it reuses. */
  deduplicated_from_id: UUID | null;
  stats: RepositoryVersionStats;
  embedding_model: string | null;
  created_at: ISODateTime;
  completed_at: ISODateTime | null;
}

export interface RepositorySource {
  type: RepositorySourceType;
  url: string | null;
  ref: string | null;
  sample: string | null;
  filename: string | null;
}

export interface Repository {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  name: string;
  source: RepositorySource;
  /** The newest version, in any status. */
  latest_version: RepositoryVersion | null;
  /** The newest ready version; reads use it unless a version is given. */
  current_version: RepositoryVersion | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface RepositoryAccepted {
  repository: Repository;
  version: RepositoryVersion;
}

export type RepositorySourceInput =
  { type: "git"; url: string; ref?: string | null } | { type: "sample"; name: string };

export interface RepositoryCreate {
  workspace_id: UUID;
  name: string;
  source: RepositorySourceInput;
}

export interface TreeFile {
  path: string;
  language: string | null;
  role: string;
  size: number;
  line_count: number;
  parse_status: string;
  parse_error_count: number;
}

export interface RepositoryTree {
  version_id: UUID;
  count: number;
  files: TreeFile[];
  /** Files left out of the snapshot, by reason. */
  skipped: Record<string, number>;
}

export interface CodeSymbol {
  id: UUID;
  kind: string;
  name: string;
  qualified_name: string;
  path: string;
  language: string | null;
  start_line: number;
  end_line: number;
  signature: string;
  parent_id: UUID | null;
  details: Record<string, unknown>;
}

export interface RepositoryFile extends TreeFile {
  version_id: UUID;
  sha256: string;
  content: string;
  symbols: CodeSymbol[];
}

export interface SymbolPage {
  count: number;
  results: CodeSymbol[];
}

export interface GraphNode {
  id: string;
  kind: string;
  label: string;
  path: string | null;
  language: string | null;
  line?: number | null;
}

export interface GraphEdge {
  source: string;
  target: string;
  kind: string;
  provenance: Provenance;
  confidence: number;
  /** Number of underlying relationships (file level). */
  weight?: number;
}

export interface CodeGraph {
  version_id: UUID;
  level: GraphLevel;
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
}

export interface ImpactItem {
  id: string;
  kind: string;
  name: string;
  qualified_name: string | null;
  path: string;
  line: number | null;
  distance: number;
  /** Relationship kinds on the paths that reach this item. */
  via: string[];
}

export interface Impact {
  version_id: UUID;
  target: { kind: "file" | "symbol"; id: string; path: string; name: string };
  depth: number;
  /** Reached through static relationships only. */
  static: ImpactItem[];
  /** Reached only through at least one inferred relationship. */
  inferred: ImpactItem[];
  files: string[];
  tests: ImpactItem[];
  endpoints: ImpactItem[];
  truncated: boolean;
}

export interface SearchHit {
  score: number;
  kind: "symbol" | "file";
  path: string;
  language: string | null;
  start_line: number;
  end_line: number;
  snippet: string;
  symbol: CodeSymbol | null;
}

export interface SearchResult {
  version_id: UUID;
  query: string;
  results: SearchHit[];
  embedding_model: string | null;
  embedding_simulated: boolean;
}

export interface RepositorySummary {
  repository_id: UUID;
  version_id: UUID;
  version_number: number;
  commit_sha: string | null;
  content_hash: string | null;
  languages: { language: string; files: number; lines: number }[];
  /** Totals; `symbols` are broken down by kind, `edges` by kind and provenance. */
  counts: Record<string, number | Record<string, number | { static: number; inferred: number }>>;
  modules: { name: string; files: number; languages: string[] }[];
  endpoints: {
    symbol_id: string;
    method: string;
    route: string;
    framework: string;
    handler: string | null;
    path: string;
    line: number;
  }[];
  models: {
    symbol_id: string;
    name: string;
    qualified_name: string;
    framework: string | null;
    path: string;
    line: number;
  }[];
  tests: { count: number; files: string[] };
  dependencies: {
    ecosystem: string;
    name: string;
    version_spec: string;
    scope: string;
    manifest: string;
  }[];
  entry_points: { path: string; line: number; kind: string; detail: string }[];
  configuration_files: string[];
  /** Symbols without static references: candidates only. */
  dead_code_candidates: {
    symbol_id: string;
    kind: string;
    name: string;
    qualified_name: string;
    path: string;
    line: number;
    inferred_references: number;
    reason: string;
  }[];
  parse_errors: { path: string; status: string; errors: number }[];
  skipped_files: Record<string, number>;
  limitations: string[];
}

export interface GraphParams {
  level: GraphLevel;
  focus?: string;
  depth?: number;
  limit?: number;
}

const base = "/api/v1/knowledge/repositories";

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const repositoriesApi = {
  list: (workspaceId: string) =>
    apiRequest<Repository[]>(`${base}${query({ workspace_id: workspaceId })}`),
  get: (repositoryId: string) => apiRequest<Repository>(`${base}/${repositoryId}`),
  /** Connect a Git URL or a bundled sample (JSON). */
  create: (body: RepositoryCreate) =>
    apiRequest<RepositoryAccepted>(base, { method: "POST", body }),
  /** Connect an uploaded `.zip` or `.tar.gz` archive (multipart). */
  upload: (workspaceId: string, name: string, file: File) => {
    const form = new FormData();
    form.append("workspace_id", workspaceId);
    form.append("name", name);
    form.append("file", file, file.name);
    return apiRequest<RepositoryAccepted>(base, { method: "POST", body: form });
  },
  remove: (repositoryId: string) =>
    apiRequest<void>(`${base}/${repositoryId}`, { method: "DELETE" }),
  /** New version: re-clone the Git ref or re-read the sample; archive repositories need a new file. */
  sync: (repositoryId: string, file?: File) => {
    let body: FormData | undefined;
    if (file) {
      body = new FormData();
      body.append("file", file, file.name);
    }
    return apiRequest<RepositoryAccepted>(`${base}/${repositoryId}/sync`, { method: "POST", body });
  },
  versions: (repositoryId: string) =>
    apiRequest<RepositoryVersion[]>(`${base}/${repositoryId}/versions`),
  tree: (repositoryId: string) => apiRequest<RepositoryTree>(`${base}/${repositoryId}/tree`),
  /** A file of the current version, or of `versionId` (a ready version). */
  file: (repositoryId: string, path: string, versionId?: string) =>
    apiRequest<RepositoryFile>(
      `${base}/${repositoryId}/files${query({ path, version_id: versionId })}`,
    ),
  symbols: (
    repositoryId: string,
    params: { kind?: SymbolKind; q?: string; path?: string; limit?: number; offset?: number } = {},
  ) => apiRequest<SymbolPage>(`${base}/${repositoryId}/symbols${query({ ...params })}`),
  graph: (repositoryId: string, params: GraphParams) =>
    apiRequest<CodeGraph>(`${base}/${repositoryId}/graph${query({ ...params })}`),
  impact: (repositoryId: string, target: { path?: string; symbol_id?: string; depth?: number }) =>
    apiRequest<Impact>(`${base}/${repositoryId}/impact${query({ ...target })}`),
  search: (repositoryId: string, body: { query: string; top_k?: number }, signal?: AbortSignal) =>
    apiRequest<SearchResult>(`${base}/${repositoryId}/search`, { method: "POST", body, signal }),
  summary: (repositoryId: string) =>
    apiRequest<RepositorySummary>(`${base}/${repositoryId}/summary`),
};

export const repositoryKeys = {
  list: (workspaceId: string) => ["workspaces", workspaceId, "repositories"] as const,
  detail: (repositoryId: string) => ["repositories", repositoryId] as const,
  // Reads depend on the current version: keying them by it refreshes them after a sync.
  versions: (repositoryId: string) => ["repositories", repositoryId, "versions"] as const,
  tree: (repositoryId: string, versionId: string) =>
    ["repositories", repositoryId, versionId, "tree"] as const,
  file: (repositoryId: string, versionId: string, path: string) =>
    ["repositories", repositoryId, versionId, "file", path] as const,
  graph: (repositoryId: string, versionId: string, params: GraphParams) =>
    ["repositories", repositoryId, versionId, "graph", params] as const,
  impact: (repositoryId: string, versionId: string, path: string) =>
    ["repositories", repositoryId, versionId, "impact", path] as const,
  summary: (repositoryId: string, versionId: string) =>
    ["repositories", repositoryId, versionId, "summary"] as const,
};
