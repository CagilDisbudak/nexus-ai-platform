/**
 * The twelve stages of the Agentic SDLC (ADR-0032), derived from what actually happened: the lead's tool
 * invocations, its sub-agent executions, and the tree's timeline. The lead may skip or reorder stages;
 * nothing here assumes it followed its instructions.
 */

import type { TimelineEntry } from "@/features/agents/execution-stream";
import { str } from "@/features/agents/sdlc/results";
import type { ExecutionStatus, ExecutionSummary, ToolInvocation } from "@/lib/api/agents";

export type StageState = "done" | "in_progress" | "waiting" | "failed" | "not_started";

export interface StageDefinition {
  key: string;
  number: number;
  label: string;
  /** What counts as evidence for the stage. */
  evidence: string;
}

export interface StageStatus extends StageDefinition {
  state: StageState;
  detail: string | null;
  /** The approval request of an approval stage. */
  approvalId?: string;
}

export const SDLC_STAGES: StageDefinition[] = [
  {
    key: "requirement_analysis",
    number: 1,
    label: "Requirement analysis",
    evidence: "The lead's first model reply",
  },
  {
    key: "repository_inspection",
    number: 2,
    label: "Repository inspection",
    evidence: "Delegation to code-intelligence",
  },
  {
    key: "policy_retrieval",
    number: 3,
    label: "Policy retrieval",
    evidence: "Knowledge search by the lead, or a further code-intelligence delegation",
  },
  {
    key: "architecture_planning",
    number: 4,
    label: "Architecture planning",
    evidence: "Delegation to architect",
  },
  {
    key: "implementation_approval",
    number: 5,
    label: "Implementation approval",
    evidence: "request_approval with stage plan",
  },
  {
    key: "code_generation",
    number: 6,
    label: "Code generation",
    evidence: "Delegation to developer",
  },
  {
    key: "test_execution",
    number: 7,
    label: "Test execution",
    evidence: "Delegation to qa, or sandbox test runs",
  },
  {
    key: "security_scanning",
    number: 8,
    label: "Security scanning",
    evidence: "Delegation to security, or sandbox security scans",
  },
  { key: "code_review", number: 9, label: "Code review", evidence: "Delegation to reviewer" },
  {
    key: "documentation",
    number: 10,
    label: "Documentation",
    evidence: "Delegation to documentation",
  },
  {
    key: "final_approval",
    number: 11,
    label: "Final approval",
    evidence: "sandbox_diff, then the pull request tool or request_approval with stage change",
  },
  {
    key: "pull_request_and_report",
    number: 12,
    label: "Pull request and report",
    evidence: "The pull request and create_report",
  },
];

export const STAGE_STATE_LABELS: Record<StageState, string> = {
  done: "Done",
  in_progress: "In progress",
  waiting: "Waiting",
  failed: "Failed",
  not_started: "Not started",
};

export interface StageInput {
  rootExecutionId: string;
  rootStatus: ExecutionStatus;
  rootErrorCode?: string | null;
  /** Tool invocations of the root execution (the SDLC lead). */
  invocations: Pick<
    ToolInvocation,
    "tool" | "status" | "arguments" | "result" | "approval_id" | "started_at"
  >[];
  /** Direct sub-agent executions of the root. */
  children: Pick<ExecutionSummary, "id" | "agent_key" | "status" | "created_at">[];
  /** Timeline events of the whole tree, in arrival order. */
  events: Pick<TimelineEntry, "type" | "executionId" | "payload">[];
}

type Invocation = StageInput["invocations"][number];

const TERMINAL = new Set<ExecutionStatus>(["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"]);
const ACTIVE = new Set<ExecutionStatus>([
  "CREATED",
  "QUEUED",
  "RUNNING",
  "WAITING_FOR_TOOL",
  "RETRYING",
]);
// The lead is working (queued or created runs have not started yet).
const STARTED = new Set<ExecutionStatus>(["RUNNING", "WAITING_FOR_TOOL", "RETRYING"]);
const PULL_REQUEST_TOOL = /(^|__|\/)create_pull_request$/;

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** The status of an execution: the stored one, or the last status event of the timeline. */
function childStatuses(input: StageInput, agent: string): ExecutionStatus[] {
  const known = new Map<string, { status: ExecutionStatus; order: number }>();
  input.children
    .filter((child) => child.agent_key === agent)
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
    .forEach((child, index) => known.set(child.id, { status: child.status, order: index }));
  // Delegations that are on the timeline but not (yet) in the stored list.
  input.events.forEach((event, index) => {
    if (event.type !== "delegated" || text(event.payload.agent) !== agent) return;
    const child = text(event.payload.child);
    if (!child || known.has(child)) return;
    let status: ExecutionStatus = "QUEUED";
    for (const later of input.events)
      if (later.executionId === child && later.type === "status" && text(later.payload.to))
        status = text(later.payload.to) as ExecutionStatus;
    known.set(child, { status, order: input.children.length + index });
  });
  return [...known.values()].sort((a, b) => a.order - b.order).map((entry) => entry.status);
}

function fromStatuses(
  statuses: ExecutionStatus[],
  agent: string,
): Pick<StageStatus, "state" | "detail"> {
  if (statuses.length === 0) return { state: "not_started", detail: null };
  const runs = statuses.length > 1 ? `${statuses.length} runs · ` : "";
  if (statuses.some((status) => ACTIVE.has(status)))
    return { state: "in_progress", detail: `${runs}${agent} is working` };
  if (statuses.some((status) => status === "WAITING_FOR_APPROVAL" || status === "PAUSED"))
    return { state: "waiting", detail: `${runs}${agent} is waiting` };
  const last = statuses[statuses.length - 1];
  if (last === "COMPLETED") return { state: "done", detail: `${runs}${agent} completed` };
  return { state: "failed", detail: `${runs}${agent} ${last?.toLowerCase().replaceAll("_", " ")}` };
}

function fromInvocation(
  call: Invocation | undefined,
): Pick<StageStatus, "state" | "detail" | "approvalId"> {
  if (!call) return { state: "not_started", detail: null };
  const approvalId = call.approval_id ?? undefined;
  const result = call.result ?? {};
  switch (call.status) {
    case "waiting_approval":
      return { state: "waiting", detail: "Waiting for a person to approve", approvalId };
    case "started":
      return { state: "in_progress", detail: null, approvalId };
    case "completed": {
      if (result.approved === false || typeof result.error === "string") {
        const comment = text(result.approver_comment);
        const reason = text(result.error).replaceAll("_", " ") || "not approved";
        return { state: "failed", detail: comment ? `${reason}: ${comment}` : reason, approvalId };
      }
      return { state: "done", detail: approvalId ? "Approved" : null, approvalId };
    }
    default:
      return { state: "failed", detail: call.status.replaceAll("_", " "), approvalId };
  }
}

/** Status of tool calls made anywhere in the tree, from the timeline (sub-agents' calls included). */
function fromToolEvents(input: StageInput, tool: string): Pick<StageStatus, "state" | "detail"> {
  let calls = 0;
  let last: string | null = null;
  for (const event of input.events) {
    if (text(event.payload.tool) !== tool) continue;
    if (event.type === "tool_call") {
      calls += 1;
      last = "started";
    } else if (event.type === "tool_result") last = text(event.payload.status) || "completed";
  }
  if (calls === 0 && last === null) return { state: "not_started", detail: null };
  if (last === "started") return { state: "in_progress", detail: null };
  if (last === "completed") return { state: "done", detail: `${calls || 1} ${tool} call(s)` };
  return { state: "failed", detail: `${tool} ${last ?? "failed"}` };
}

function merge(
  ...parts: Pick<StageStatus, "state" | "detail">[]
): Pick<StageStatus, "state" | "detail"> {
  for (const state of ["in_progress", "waiting", "done", "failed"] as StageState[]) {
    const found = parts.find((part) => part.state === state);
    if (found) return found;
  }
  return { state: "not_started", detail: null };
}

function latest(
  invocations: Invocation[],
  match: (call: Invocation) => boolean,
): Invocation | undefined {
  return invocations
    .filter(match)
    .sort((a, b) => a.started_at.localeCompare(b.started_at))
    .at(-1);
}

export function deriveStages(input: StageInput): StageStatus[] {
  const calls = input.invocations;
  const delegation = (agent: string) => fromStatuses(childStatuses(input, agent), agent);

  const inspection = childStatuses(input, "code-intelligence");
  const policySearch = latest(calls, (call) => call.tool === "knowledge_search");
  const plan = latest(
    calls,
    (call) => call.tool === "request_approval" && call.arguments.stage === "plan",
  );
  const change = latest(
    calls,
    (call) => call.tool === "request_approval" && call.arguments.stage === "change",
  );
  const pull = latest(calls, (call) => PULL_REQUEST_TOOL.test(call.tool));
  const diff = latest(calls, (call) => call.tool === "sandbox_diff");
  const report = latest(calls, (call) => call.tool === "create_report");

  // An approval announced on the timeline before the stored invocation caught up.
  const announced = (stage: string) =>
    input.events.some(
      (event) =>
        event.type === "approval_requested" && text(event.payload.tool) === `sdlc.${stage}`,
    );

  const states: Record<string, Pick<StageStatus, "state" | "detail" | "approvalId">> = {
    repository_inspection: fromStatuses(inspection.slice(0, 1), "code-intelligence"),
    policy_retrieval: merge(
      fromInvocation(policySearch),
      fromStatuses(inspection.slice(1), "code-intelligence"),
    ),
    architecture_planning: delegation("architect"),
    implementation_approval:
      plan || !announced("plan")
        ? fromInvocation(plan)
        : { state: "waiting", detail: "Waiting for a person to approve" },
    code_generation: delegation("developer"),
    test_execution: merge(delegation("qa"), fromToolEvents(input, "sandbox_run_tests")),
    security_scanning: merge(
      delegation("security"),
      fromToolEvents(input, "sandbox_security_scan"),
    ),
    code_review: delegation("reviewer"),
    documentation: delegation("documentation"),
  };

  // Final approval: the pull request tool (its approval binds the exact patch), or a change approval.
  if (pull) {
    const outcome = fromInvocation(pull);
    states.final_approval =
      outcome.state === "done" ? { ...outcome, detail: "Approved; pull request created" } : outcome;
  } else if (change || announced("change")) {
    states.final_approval = change
      ? fromInvocation(change)
      : { state: "waiting", detail: "Waiting for a person to approve" };
  } else if (diff) {
    states.final_approval = {
      state: "in_progress",
      detail: "Diff computed; approval not requested yet",
    };
  } else states.final_approval = { state: "not_started", detail: null };

  // Pull request and report.
  const pullRequest = (
    pull?.status === "completed"
      ? (pull.result?.structured as Record<string, unknown> | undefined)
      : undefined
  )?.pull_request as Record<string, unknown> | undefined;
  const pullDetail = pullRequest
    ? `Pull request #${str(pullRequest.number, "?")}${pullRequest.branch ? ` on ${text(pullRequest.branch)}` : ""}`
    : null;
  if (report) {
    const outcome = fromInvocation(report);
    states.pull_request_and_report = {
      ...outcome,
      detail:
        [pullDetail, outcome.state === "done" ? "Report saved" : outcome.detail]
          .filter(Boolean)
          .join(" · ") || null,
    };
  } else if (pullDetail)
    states.pull_request_and_report = { state: "in_progress", detail: pullDetail };
  else states.pull_request_and_report = { state: "not_started", detail: null };

  // Requirement analysis: the lead replied at least once, or any later stage started.
  const replied = input.events.some(
    (event) => event.type === "model_response" && event.executionId === input.rootExecutionId,
  );
  const laterStarted = Object.values(states).some((state) => state.state !== "not_started");
  if (replied || laterStarted) states.requirement_analysis = { state: "done", detail: null };
  else if (STARTED.has(input.rootStatus))
    states.requirement_analysis = { state: "in_progress", detail: null };
  else if (TERMINAL.has(input.rootStatus) && input.rootStatus !== "COMPLETED")
    states.requirement_analysis = {
      state: "failed",
      detail: input.rootErrorCode ? `Run ended: ${input.rootErrorCode}` : "Run ended",
    };
  else states.requirement_analysis = { state: "not_started", detail: null };

  const ended = TERMINAL.has(input.rootStatus);
  return SDLC_STAGES.map((stage) => {
    const status = states[stage.key] ?? { state: "not_started" as const, detail: null };
    // Once the run is over, nothing is still in progress or waiting.
    if (ended && (status.state === "in_progress" || status.state === "waiting"))
      return {
        ...stage,
        ...status,
        state: "failed",
        detail: "The run ended before this stage finished",
      };
    return { ...stage, ...status };
  });
}
