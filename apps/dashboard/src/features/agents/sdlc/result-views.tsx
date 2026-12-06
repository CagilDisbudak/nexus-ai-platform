import { CircleCheckIcon, ShieldCheckIcon, TriangleAlertIcon } from "lucide-react";
import { useId, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { SEVERITIES } from "@/features/agents/sdlc/results";
import type { SandboxRun, SecurityResults, TestResults } from "@/lib/api/sandboxes";
import { formatDateTime } from "@/lib/utils";

const CASE_VARIANTS = {
  passed: "success",
  failed: "destructive",
  error: "destructive",
  skipped: "secondary",
} as const;

const SEVERITY_VARIANTS: Record<string, "destructive" | "warning" | "info" | "secondary"> = {
  HIGH: "destructive",
  MEDIUM: "warning",
  LOW: "info",
  UNDEFINED: "secondary",
};

function Count({
  label,
  value,
  variant,
}: {
  label: string;
  value: number;
  variant: "success" | "destructive" | "secondary" | "warning" | "info" | "outline";
}) {
  return (
    <Badge variant={value === 0 && variant !== "success" ? "outline" : variant} className="text-sm">
      {label} <span className="tabular-nums">{value}</span>
    </Badge>
  );
}

/** When, how long, and how a sandbox run ended; its output is untrusted and shown only on request. */
export function RunMeta({ run }: { run: SandboxRun }) {
  const output = [run.stdout, run.stderr].filter(Boolean).join("\n");
  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      <p>
        Ran {formatDateTime(run.created_at)} · {(run.duration_ms / 1000).toFixed(1)} s · exit code{" "}
        <span className="font-mono">{run.exit_code ?? "—"}</span>
        {run.timed_out && <span className="text-destructive"> · timed out</span>}
      </p>
      {output && (
        <details>
          <summary className="cursor-pointer select-none hover:text-foreground">
            Output (untrusted tool output
            {run.stdout_truncated || run.stderr_truncated ? ", truncated" : ""})
          </summary>
          <pre className="mt-1 max-h-72 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap text-foreground">
            {output}
          </pre>
        </details>
      )}
    </div>
  );
}

/** Totals and test cases of a pytest run (JUnit), failures first. */
export function TestResultsView({ results }: { results: TestResults }) {
  const [failuresOnly, setFailuresOnly] = useState(false);
  const toggleId = useId();
  const cases = [...(results.cases ?? [])].sort(
    (a, b) =>
      Number(a.status === "passed" || a.status === "skipped") -
        Number(b.status === "passed" || b.status === "skipped") ||
      `${a.classname}${a.name}`.localeCompare(`${b.classname}${b.name}`),
  );
  const shown = failuresOnly
    ? cases.filter((item) => item.status === "failed" || item.status === "error")
    : cases;
  const green = results.failed === 0 && results.errors === 0 && results.total > 0;
  return (
    <div className="space-y-3" data-testid="test-results">
      <div className="flex flex-wrap items-center gap-2" aria-label="Test totals" role="group">
        {green ? (
          <CircleCheckIcon className="size-5 text-success" aria-hidden />
        ) : (
          <TriangleAlertIcon className="size-5 text-destructive" aria-hidden />
        )}
        <Count label="Passed" value={results.passed} variant="success" />
        <Count label="Failed" value={results.failed} variant="destructive" />
        <Count label="Errors" value={results.errors} variant="destructive" />
        <Count label="Skipped" value={results.skipped} variant="secondary" />
        <span className="text-sm text-muted-foreground tabular-nums">
          {results.total} total
          {results.duration ? ` · ${results.duration.toFixed(2)} s` : ""}
        </span>
        {cases.length > 0 && (
          <div className="ml-auto flex items-center gap-2">
            <Checkbox
              id={toggleId}
              checked={failuresOnly}
              onCheckedChange={(checked) => setFailuresOnly(checked === true)}
            />
            <Label htmlFor={toggleId} className="text-xs font-normal">
              Failures only
            </Label>
          </div>
        )}
      </div>
      {cases.length === 0 ? (
        <p className="text-sm text-muted-foreground">The report lists no test cases.</p>
      ) : (
        <Table aria-label="Test cases">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Status</TableHead>
              <TableHead>Test</TableHead>
              <TableHead className="text-right">Time</TableHead>
              <TableHead>Message</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {shown.map((item, index) => (
              <TableRow key={`${item.classname}::${item.name}:${index}`}>
                <TableCell className="align-top">
                  <Badge variant={CASE_VARIANTS[item.status]}>{item.status}</Badge>
                </TableCell>
                <TableCell className="max-w-96 align-top font-mono text-xs break-all">
                  {item.classname ? `${item.classname}::` : ""}
                  {item.name}
                </TableCell>
                <TableCell className="text-right align-top text-xs tabular-nums">
                  {item.time.toFixed(3)} s
                </TableCell>
                <TableCell className="max-w-md align-top">
                  {item.message && (
                    <pre className="max-h-32 overflow-auto font-mono text-[11px] whitespace-pre-wrap text-muted-foreground">
                      {item.message}
                    </pre>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {results.cases_truncated && (
        <p className="text-xs text-muted-foreground">
          Only the first {cases.length} of {results.total} cases were recorded.
        </p>
      )}
    </div>
  );
}

/** Bandit findings with counts by severity. */
export function SecurityFindingsView({ results }: { results: SecurityResults }) {
  const findings = [...(results.findings ?? [])].sort(
    (a, b) =>
      SEVERITIES.indexOf(a.severity as (typeof SEVERITIES)[number]) -
        SEVERITIES.indexOf(b.severity as (typeof SEVERITIES)[number]) ||
      a.filename.localeCompare(b.filename) ||
      a.line - b.line,
  );
  const counts = results.counts ?? {};
  return (
    <div className="space-y-3" data-testid="security-results">
      <div
        className="flex flex-wrap items-center gap-2"
        aria-label="Findings by severity"
        role="group"
      >
        {(results.total ?? findings.length) === 0 ? (
          <ShieldCheckIcon className="size-5 text-success" aria-hidden />
        ) : (
          <TriangleAlertIcon className="size-5 text-warning" aria-hidden />
        )}
        {SEVERITIES.map((severity) => (
          <Count
            key={severity}
            label={
              severity === "UNDEFINED"
                ? "Undefined"
                : severity.charAt(0) + severity.slice(1).toLowerCase()
            }
            value={counts[severity] ?? 0}
            variant={SEVERITY_VARIANTS[severity] ?? "secondary"}
          />
        ))}
        <span className="text-sm text-muted-foreground tabular-nums">
          {results.total ?? findings.length} findings
        </span>
      </div>
      {findings.length === 0 ? (
        <p className="text-sm text-muted-foreground">Bandit reported no findings.</p>
      ) : (
        <Table aria-label="Security findings">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Severity</TableHead>
              <TableHead>Confidence</TableHead>
              <TableHead>Test</TableHead>
              <TableHead>Location</TableHead>
              <TableHead>Finding</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {findings.map((finding, index) => (
              <TableRow key={`${finding.filename}:${finding.line}:${finding.test_id}:${index}`}>
                <TableCell className="align-top">
                  <Badge variant={SEVERITY_VARIANTS[finding.severity] ?? "secondary"}>
                    {finding.severity}
                  </Badge>
                </TableCell>
                <TableCell className="align-top text-xs">{finding.confidence}</TableCell>
                <TableCell className="align-top">
                  <span className="font-mono text-xs">{finding.test_id}</span>
                  {finding.test_name && (
                    <span className="block text-[11px] text-muted-foreground">
                      {finding.test_name}
                    </span>
                  )}
                </TableCell>
                <TableCell className="align-top font-mono text-xs break-all">
                  {finding.filename}:{finding.line}
                </TableCell>
                <TableCell className="max-w-md align-top text-sm">{finding.text}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {results.findings_truncated && (
        <p className="text-xs text-muted-foreground">
          Only the first {findings.length} findings were recorded.
        </p>
      )}
      {(results.errors ?? []).length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground">
            {results.errors?.length} files could not be scanned
          </summary>
          <ul className="mt-1 space-y-0.5">
            {results.errors?.map((error) => (
              <li key={error.filename}>
                <span className="font-mono">{error.filename}</span> — {error.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
