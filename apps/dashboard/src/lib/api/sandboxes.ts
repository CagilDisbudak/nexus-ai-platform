/** Types and calls for the sandbox runner (contract: docs/api/openapi/sandbox-runner.json). */

import { apiRequest } from "@/lib/api/client";
import type { ISODateTime, UUID } from "@/lib/api/types";

export type SandboxStatus = "creating" | "ready" | "failed" | "destroyed" | "expired";
export type SandboxCommand = "tests" | "security_scan" | "diff" | "commit";

export interface Sandbox {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  repository_id: UUID;
  version_id: UUID | null;
  execution_id: UUID | null;
  status: SandboxStatus;
  image: string;
  limits: Record<string, unknown>;
  base_commit: string | null;
  error: string | null;
  created_by: string;
  created_at: ISODateTime;
  expires_at: ISODateTime;
  destroyed_at: ISODateTime | null;
}

export interface SandboxTreeEntry {
  path: string;
  type: "file" | "directory" | "symlink" | "other";
  size: number;
}

export interface SandboxTree {
  entries: SandboxTreeEntry[];
  truncated: boolean;
}

export interface SandboxFile {
  path: string;
  content: string;
  size: number;
  sha256: string;
}

export interface SandboxDiff {
  base_commit: string;
  diff: string;
  stat: string;
  truncated: boolean;
  files_changed: number;
  insertions: number;
  deletions: number;
}

/** A pytest JUnit report as the runner parses it (`nexus_sandbox.commands.parse_junit`). */
export interface TestResults {
  passed: number;
  failed: number;
  errors: number;
  skipped: number;
  total: number;
  duration?: number;
  cases?: {
    classname: string;
    name: string;
    status: "passed" | "failed" | "error" | "skipped";
    time: number;
    message: string;
  }[];
  cases_truncated?: boolean;
}

/** A Bandit report as the runner parses it (`nexus_sandbox.commands.parse_bandit`). */
export interface SecurityResults {
  findings?: {
    test_id: string;
    test_name: string;
    severity: string;
    confidence: string;
    filename: string;
    line: number;
    text: string;
  }[];
  counts?: Record<string, number>;
  total?: number;
  errors?: { filename: string; reason: string }[];
  findings_truncated?: boolean;
}

export interface SandboxRun {
  id: UUID;
  sandbox_id: UUID;
  command: SandboxCommand;
  args: Record<string, unknown>;
  exit_code: number | null;
  timed_out: boolean;
  duration_ms: number;
  /** Untrusted tool output, truncated to the runner's limit. */
  stdout: string;
  stderr: string;
  stdout_truncated: boolean;
  stderr_truncated: boolean;
  /** Parsed report: JUnit totals and cases, Bandit findings, diff statistics, or the commit. */
  results: Record<string, unknown> | null;
  created_by: string;
  created_at: ISODateTime;
}

const base = "/api/v1/sandboxes";

export const sandboxesApi = {
  list: (workspaceId: string, executionId?: string) => {
    const search = new URLSearchParams({ workspace_id: workspaceId });
    if (executionId) search.set("execution_id", executionId);
    return apiRequest<Sandbox[]>(`${base}?${search.toString()}`);
  },
  get: (sandboxId: string) => apiRequest<Sandbox>(`${base}/${sandboxId}`),
  tree: (sandboxId: string) => apiRequest<SandboxTree>(`${base}/${sandboxId}/tree`),
  file: (sandboxId: string, path: string) =>
    apiRequest<SandboxFile>(`${base}/${sandboxId}/files?${new URLSearchParams({ path })}`),
  diff: (sandboxId: string) => apiRequest<SandboxDiff>(`${base}/${sandboxId}/diff`),
  runs: (sandboxId: string) => apiRequest<SandboxRun[]>(`${base}/${sandboxId}/runs`),
};

export const sandboxKeys = {
  forExecution: (workspaceId: string, executionId: string) =>
    ["workspaces", workspaceId, "sandboxes", executionId] as const,
  tree: (sandboxId: string) => ["sandboxes", sandboxId, "tree"] as const,
  file: (sandboxId: string, path: string) => ["sandboxes", sandboxId, "file", path] as const,
  diff: (sandboxId: string) => ["sandboxes", sandboxId, "diff"] as const,
  runs: (sandboxId: string) => ["sandboxes", sandboxId, "runs"] as const,
};
