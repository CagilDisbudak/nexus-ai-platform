import { describe, expect, it } from "vitest";

import { deriveStages, SDLC_STAGES, type StageInput } from "@/features/agents/sdlc/stages";
import type { ExecutionStatus } from "@/lib/api/agents";

const ROOT = "0193b7c2-0000-7000-8000-0000000000e1";
const APPROVAL = "0193b7c2-0000-7000-8000-0000000000a9";

let clock = 0;
function at(): string {
  clock += 1;
  return `2026-12-06T10:00:${String(clock).padStart(2, "0")}Z`;
}

function child(agent: string, status: ExecutionStatus, id = `${agent}-${clock}`) {
  return { id, agent_key: agent, status, created_at: at() };
}

function call(
  tool: string,
  status: string,
  extra: Partial<StageInput["invocations"][number]> = {},
): StageInput["invocations"][number] {
  return {
    tool,
    status,
    arguments: {},
    result: null,
    approval_id: null,
    started_at: at(),
    ...extra,
  };
}

function input(overrides: Partial<StageInput>): StageInput {
  return {
    rootExecutionId: ROOT,
    rootStatus: "RUNNING",
    rootErrorCode: null,
    invocations: [],
    children: [],
    events: [],
    ...overrides,
  };
}

function states(stages: ReturnType<typeof deriveStages>): Record<string, string> {
  return Object.fromEntries(stages.map((stage) => [stage.key, stage.state]));
}

const replied = { type: "model_response", executionId: ROOT, payload: { iteration: 1 } };

describe("deriveStages", () => {
  it("lists the twelve stages of ADR-0032 in order", () => {
    const stages = deriveStages(input({ rootStatus: "QUEUED" }));
    expect(stages.map((stage) => stage.number)).toEqual(SDLC_STAGES.map((_, index) => index + 1));
    expect(stages.every((stage) => stage.state === "not_started")).toBe(true);
  });

  it("marks requirement analysis failed when the run ends before the lead's first reply", () => {
    const stages = deriveStages(
      input({ rootStatus: "FAILED", rootErrorCode: "no_eligible_model" }),
    );
    expect(stages[0]).toMatchObject({ state: "failed", detail: "Run ended: no_eligible_model" });
    expect(stages.slice(1).every((stage) => stage.state === "not_started")).toBe(true);
  });

  it("is in progress while the lead analyzes the requirement", () => {
    expect(deriveStages(input({ rootStatus: "RUNNING" }))[0]?.state).toBe("in_progress");
  });

  it("waits for the plan approval after inspection, policies, and planning", () => {
    const stages = deriveStages(
      input({
        rootStatus: "WAITING_FOR_APPROVAL",
        events: [replied],
        children: [child("code-intelligence", "COMPLETED"), child("architect", "COMPLETED")],
        invocations: [
          call("delegate_to_agent", "completed"),
          call("knowledge_search", "completed", { result: { passages: [] } }),
          call("request_approval", "waiting_approval", {
            arguments: { stage: "plan", summary: "Add PATCH /accounts/{id}/daily-limit" },
            approval_id: APPROVAL,
          }),
        ],
      }),
    );
    expect(states(stages)).toMatchObject({
      requirement_analysis: "done",
      repository_inspection: "done",
      policy_retrieval: "done",
      architecture_planning: "done",
      implementation_approval: "waiting",
      code_generation: "not_started",
      pull_request_and_report: "not_started",
    });
    expect(stages[4]).toMatchObject({ approvalId: APPROVAL });
  });

  it("shows a waiting approval announced on the timeline before the invocation is stored", () => {
    const stages = deriveStages(
      input({
        rootStatus: "WAITING_FOR_APPROVAL",
        events: [
          replied,
          {
            type: "approval_requested",
            executionId: ROOT,
            payload: { stage: "plan", tool: "sdlc.plan" },
          },
        ],
      }),
    );
    expect(states(stages).implementation_approval).toBe("waiting");
  });

  it("marks a rejected plan failed with the approver's comment", () => {
    const stages = deriveStages(
      input({
        events: [replied],
        invocations: [
          call("request_approval", "completed", {
            arguments: { stage: "plan" },
            approval_id: APPROVAL,
            result: {
              approved: false,
              error: "approval_rejected",
              approver_comment: "Add rate limits",
            },
          }),
        ],
      }),
    );
    expect(stages[4]).toMatchObject({
      state: "failed",
      detail: "approval rejected: Add rate limits",
    });
  });

  it("derives a complete run, including a second QA round and the pull request", () => {
    const stages = deriveStages(
      input({
        rootStatus: "COMPLETED",
        events: [replied],
        children: [
          child("code-intelligence", "COMPLETED"),
          child("code-intelligence", "COMPLETED"),
          child("architect", "COMPLETED"),
          child("developer", "COMPLETED"),
          child("qa", "FAILED"),
          child("developer", "COMPLETED"),
          child("qa", "COMPLETED"),
          child("security", "COMPLETED"),
          child("reviewer", "COMPLETED"),
          child("documentation", "COMPLETED"),
        ],
        invocations: [
          call("request_approval", "completed", {
            arguments: { stage: "plan" },
            approval_id: APPROVAL,
            result: { approved: true },
          }),
          call("sandbox_diff", "completed", { result: { diff: "diff --git a/x b/x" } }),
          call("mcp__desk__create_pull_request", "completed", {
            approval_id: "0193b7c2-0000-7000-8000-0000000000aa",
            result: { structured: { pull_request: { number: 3, branch: "nexus/daily-limit" } } },
          }),
          call("sandbox_commit", "completed"),
          call("create_report", "completed"),
        ],
      }),
    );
    expect(stages.every((stage) => stage.state === "done")).toBe(true);
    // The second code-intelligence delegation counts as policy retrieval (requirement documents).
    expect(stages[2]?.detail).toBe("code-intelligence completed");
    expect(stages[6]?.detail).toBe("2 runs · qa completed");
    expect(stages[10]).toMatchObject({
      detail: "Approved; pull request created",
      approvalId: "0193b7c2-0000-7000-8000-0000000000aa",
    });
    expect(stages[11]?.detail).toBe("Pull request #3 on nexus/daily-limit · Report saved");
  });

  it("waits for the change approval of the pull request tool", () => {
    const stages = deriveStages(
      input({
        rootStatus: "WAITING_FOR_APPROVAL",
        events: [replied],
        invocations: [
          call("sandbox_diff", "completed"),
          call("mcp__desk__create_pull_request", "waiting_approval", { approval_id: APPROVAL }),
        ],
      }),
    );
    expect(stages[10]).toMatchObject({ state: "waiting", approvalId: APPROVAL });
    expect(stages[11]?.state).toBe("not_started");
  });

  it("uses a change approval when no pull request tool is available", () => {
    const base = { rootStatus: "RUNNING" as const, events: [replied] };
    expect(
      deriveStages(input({ ...base, invocations: [call("sandbox_diff", "completed")] }))[10],
    ).toMatchObject({
      state: "in_progress",
      detail: "Diff computed; approval not requested yet",
    });
    const approved = deriveStages(
      input({
        ...base,
        invocations: [
          call("sandbox_diff", "completed"),
          call("request_approval", "completed", {
            arguments: { stage: "change" },
            result: { approved: true },
          }),
        ],
      }),
    );
    expect(approved[10]?.state).toBe("done");
  });

  it("follows delegations from the timeline before the stored children catch up", () => {
    const stages = deriveStages(
      input({
        events: [
          replied,
          { type: "delegated", executionId: ROOT, payload: { child: "c1", agent: "developer" } },
          { type: "status", executionId: "c1", payload: { from: "QUEUED", to: "RUNNING" } },
        ],
      }),
    );
    expect(stages[5]).toMatchObject({ state: "in_progress", detail: "developer is working" });
  });

  it("counts sandbox test runs and scans made by any agent of the tree", () => {
    const stages = deriveStages(
      input({
        events: [
          replied,
          { type: "tool_call", executionId: "dev", payload: { tool: "sandbox_run_tests" } },
          {
            type: "tool_result",
            executionId: "dev",
            payload: { tool: "sandbox_run_tests", status: "completed" },
          },
          { type: "tool_call", executionId: "sec", payload: { tool: "sandbox_security_scan" } },
        ],
      }),
    );
    expect(states(stages)).toMatchObject({
      test_execution: "done",
      security_scanning: "in_progress",
    });
  });

  it("marks unfinished stages failed once the run has ended", () => {
    const stages = deriveStages(
      input({
        rootStatus: "CANCELLED",
        events: [replied],
        children: [child("developer", "RUNNING")],
        invocations: [
          call("request_approval", "waiting_approval", { arguments: { stage: "plan" } }),
        ],
      }),
    );
    expect(stages[4]).toMatchObject({
      state: "failed",
      detail: "The run ended before this stage finished",
    });
    expect(stages[5]?.state).toBe("failed");
    expect(stages[0]?.state).toBe("done");
  });
});
