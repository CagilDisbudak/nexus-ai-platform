import type {
  ExecutionCommand,
  ExecutionStatus,
  MemoryKind,
  MemoryStatus,
  ToolName,
} from "@/lib/api/agents";

export interface ToolOption {
  value: ToolName;
  label: string;
  description: string;
  sideEffect: boolean;
}

/** The engine's built-in tools (services/agent-engine tool catalog). */
export const TOOLS: ToolOption[] = [
  {
    value: "knowledge_search",
    label: "Knowledge search",
    description: "Search the workspace's knowledge bases for cited passages.",
    sideEffect: false,
  },
  {
    value: "delegate_to_agent",
    label: "Delegate to agent",
    description: "Hand a sub-task to one of the configured sub-agents.",
    sideEffect: false,
  },
  {
    value: "recall_memory",
    label: "Recall memory",
    description: "Look up approved long-term memories.",
    sideEffect: false,
  },
  {
    value: "propose_memory",
    label: "Propose memory",
    description: "Suggest a memory; a person approves it before it is used.",
    sideEffect: true,
  },
  {
    value: "create_report",
    label: "Create report",
    description: "Save a Markdown report as an execution artifact.",
    sideEffect: true,
  },
];

export const TOOL_LABELS: Record<string, string> = Object.fromEntries(
  TOOLS.map((tool) => [tool.value, tool.label]),
);

export type BadgeVariant = "default" | "secondary" | "success" | "warning" | "destructive" | "info";

export const STATUS_LABELS: Record<ExecutionStatus, string> = {
  CREATED: "Created",
  QUEUED: "Queued",
  RUNNING: "Running",
  WAITING_FOR_TOOL: "Waiting for tool",
  WAITING_FOR_APPROVAL: "Waiting for approval",
  PAUSED: "Paused",
  RETRYING: "Retrying",
  COMPLETED: "Completed",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
  TIMED_OUT: "Timed out",
};

export const STATUS_VARIANTS: Record<ExecutionStatus, BadgeVariant> = {
  CREATED: "secondary",
  QUEUED: "secondary",
  RUNNING: "info",
  WAITING_FOR_TOOL: "info",
  WAITING_FOR_APPROVAL: "warning",
  PAUSED: "warning",
  RETRYING: "warning",
  COMPLETED: "success",
  FAILED: "destructive",
  CANCELLED: "secondary",
  TIMED_OUT: "destructive",
};

export const EXECUTION_STATUSES = Object.keys(STATUS_LABELS) as ExecutionStatus[];

const TERMINAL = new Set<ExecutionStatus>(["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"]);

export function isTerminal(status: ExecutionStatus): boolean {
  return TERMINAL.has(status);
}

// Codes that describe waiting (for an approval, or for a resume after one); the engine keeps the last
// code on the execution, so they linger after the run continues.
const WAITING_CODES = new Set(["approval_required", "resume_required"]);

/** Whether an execution's error code should be shown as a failure. */
export function isFailureCode(status: ExecutionStatus, code: string | null): code is string {
  if (code === null) return false;
  return !WAITING_CODES.has(code) || status === "FAILED" || status === "TIMED_OUT";
}

/** Commands the engine accepts for a top-level execution in this state (mirrors the API's rules). */
export function availableCommands(status: ExecutionStatus): ExecutionCommand[] {
  const commands: ExecutionCommand[] = [];
  if (["QUEUED", "RUNNING", "WAITING_FOR_TOOL", "RETRYING"].includes(status))
    commands.push("pause");
  if (status === "PAUSED") commands.push("resume");
  if (status === "FAILED") commands.push("retry");
  if (!isTerminal(status)) commands.push("cancel");
  return commands;
}

export const MEMORY_KINDS: { value: MemoryKind; label: string; description: string }[] = [
  { value: "preference", label: "Preference", description: "How people here want things done." },
  { value: "insight", label: "Insight", description: "Something learned while working." },
  { value: "summary", label: "Summary", description: "A condensed outcome of earlier work." },
  { value: "knowledge", label: "Knowledge", description: "A durable fact about the domain." },
];

export const MEMORY_KIND_LABELS: Record<MemoryKind, string> = Object.fromEntries(
  MEMORY_KINDS.map((kind) => [kind.value, kind.label]),
) as Record<MemoryKind, string>;

export const MEMORY_STATUS_LABELS: Record<MemoryStatus, string> = {
  pending: "Pending review",
  approved: "Approved",
  rejected: "Rejected",
};

export const MEMORY_STATUS_VARIANTS: Record<MemoryStatus, BadgeVariant> = {
  pending: "warning",
  approved: "success",
  rejected: "secondary",
};

export function formatUsd(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const amount = Number(value);
  if (!Number.isFinite(amount)) return String(value);
  if (amount === 0) return "$0";
  return amount < 0.01 ? `$${amount.toPrecision(2)}` : `$${amount.toFixed(2)}`;
}
