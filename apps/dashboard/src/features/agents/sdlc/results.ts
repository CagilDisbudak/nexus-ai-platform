/** Narrowing of recorded sandbox results (untyped JSON from runs, tool invocations, and the report). */

import type { SandboxRun, SecurityResults, TestResults } from "@/lib/api/sandboxes";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A string or number as text; anything else becomes the fallback. */
export function str(value: unknown, fallback = ""): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  return fallback;
}

function count(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** A JUnit summary, or null when the value is not one (for example a parse error). */
export function asTestResults(value: unknown): TestResults | null {
  if (!isRecord(value) || typeof value.total !== "number") return null;
  const cases = Array.isArray(value.cases)
    ? value.cases.filter(isRecord).map((item) => ({
        classname: str(item.classname),
        name: str(item.name),
        status: (["passed", "failed", "error", "skipped"].includes(str(item.status))
          ? item.status
          : "error") as "passed" | "failed" | "error" | "skipped",
        time: count(item.time),
        message: str(item.message),
      }))
    : [];
  return {
    passed: count(value.passed),
    failed: count(value.failed),
    errors: count(value.errors),
    skipped: count(value.skipped),
    total: count(value.total),
    duration: count(value.duration),
    cases,
    cases_truncated: value.cases_truncated === true,
  };
}

export const SEVERITIES = ["HIGH", "MEDIUM", "LOW", "UNDEFINED"] as const;

/** A Bandit summary, or null when the value is not one. */
export function asSecurityResults(value: unknown): SecurityResults | null {
  if (!isRecord(value) || !(Array.isArray(value.findings) || isRecord(value.counts))) return null;
  const findings = Array.isArray(value.findings)
    ? value.findings.filter(isRecord).map((item) => ({
        test_id: str(item.test_id),
        test_name: str(item.test_name),
        severity: str(item.severity, "UNDEFINED").toUpperCase(),
        confidence: str(item.confidence, "UNDEFINED").toUpperCase(),
        filename: str(item.filename),
        line: count(item.line),
        text: str(item.text),
      }))
    : [];
  const counts: Record<string, number> = {};
  if (isRecord(value.counts))
    for (const [severity, amount] of Object.entries(value.counts)) counts[severity] = count(amount);
  else
    for (const finding of findings) counts[finding.severity] = (counts[finding.severity] ?? 0) + 1;
  return {
    findings,
    counts,
    total: typeof value.total === "number" ? value.total : findings.length,
    errors: Array.isArray(value.errors)
      ? value.errors.filter(isRecord).map((item) => ({
          filename: str(item.filename),
          reason: str(item.reason),
        }))
      : [],
    findings_truncated: value.findings_truncated === true,
  };
}

/** The newest run of a command (runs are listed in any order). */
export function latestRun(runs: SandboxRun[] | undefined, command: SandboxRun["command"]) {
  return (runs ?? [])
    .filter((run) => run.command === command)
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
    .at(-1);
}

/** A live sandbox first, otherwise the newest one (destroyed or expired sandboxes keep their records). */
export function pickSandbox<T extends { status: string; created_at: string }>(
  sandboxes: T[],
): T | null {
  const sorted = [...sandboxes].sort((a, b) => b.created_at.localeCompare(a.created_at));
  return (
    sorted.find((item) => item.status === "ready" || item.status === "creating") ??
    sorted[0] ??
    null
  );
}
