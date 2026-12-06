import { FileTextIcon, GitPullRequestIcon } from "lucide-react";
import type * as React from "react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ExecutionStatusBadge } from "@/features/agents/execution-parts";
import { formatUsd, TOOL_LABELS } from "@/features/agents/labels";
import { asSecurityResults, asTestResults, SEVERITIES, str } from "@/features/agents/sdlc/results";
import type { ExecutionReport } from "@/lib/api/agents";
import { shortId } from "@/lib/utils";

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${Math.round(seconds - minutes * 60)} s`;
}

function Kpi({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="rounded-md border px-3 py-2">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Section({
  title,
  description,
  children,
  flush = false,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
  flush?: boolean;
}) {
  return (
    <Card className="overflow-hidden" role="region" aria-label={title}>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className={flush ? "p-0" : undefined}>{children}</CardContent>
    </Card>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-6 pb-4 text-sm text-muted-foreground">{children}</p>;
}

function isHttp(value: unknown): value is string {
  return typeof value === "string" && /^https?:\/\//i.test(value);
}

/**
 * The factual execution report (`GET /executions/{id}/report`): computed by the agent engine from its
 * records, never written by a model.
 */
export function ReportView({
  report,
  executionHref,
  approvalHref,
}: {
  report: ExecutionReport;
  executionHref: (executionId: string) => string;
  approvalHref: (approvalId: string) => string;
}) {
  const tests = asTestResults(report.tests);
  const security = asSecurityResults(report.security);
  const audit = Object.entries(report.audit_actions);
  return (
    <div className="grid gap-4" data-testid="execution-report">
      <p className="text-xs text-muted-foreground">
        Computed from the platform's records (executions, tool invocations, sandbox runs, approvals,
        and audit events), not written by a model.
      </p>
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-4" aria-label="Report totals">
        <Kpi label="Duration" value={formatDuration(report.duration_seconds)} />
        <Kpi label="Model calls" value={report.model_calls.toLocaleString("en")} />
        <Kpi label="Tokens" value={report.tokens_used.toLocaleString("en")} />
        <Kpi label="Cost" value={formatUsd(report.cost_usd)} />
      </dl>

      <Section title="Agents" description="Every execution of the tree." flush>
        <Table aria-label="Agents">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Agent</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Iterations</TableHead>
              <TableHead className="text-right">Tokens</TableHead>
              <TableHead className="text-right">Cost</TableHead>
              <TableHead className="text-right">Duration</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {report.agents.map((agent) => (
              <TableRow key={agent.execution_id}>
                <TableCell>
                  <span style={{ paddingLeft: `${agent.depth * 14}px` }}>
                    <Link
                      to={executionHref(agent.execution_id)}
                      className="font-mono underline-offset-2 hover:underline"
                    >
                      {agent.agent_key || shortId(agent.execution_id)}
                    </Link>
                  </span>
                </TableCell>
                <TableCell>
                  <ExecutionStatusBadge status={agent.status} />
                </TableCell>
                <TableCell className="text-right tabular-nums">{agent.iterations}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {agent.tokens_used.toLocaleString("en")}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatUsd(agent.cost_usd)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatDuration(agent.duration_seconds)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Tool calls" description="By tool and outcome." flush>
          {report.tool_calls.length === 0 ? (
            <Empty>No tool was called.</Empty>
          ) : (
            <Table aria-label="Tool calls">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Tool</TableHead>
                  <TableHead className="text-right">Total</TableHead>
                  <TableHead className="text-right">Completed</TableHead>
                  <TableHead className="text-right">Failed</TableHead>
                  <TableHead className="text-right">Denied</TableHead>
                  <TableHead className="text-right">Waiting</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {report.tool_calls.map((stats) => (
                  <TableRow key={stats.tool}>
                    <TableCell className="text-sm">
                      {TOOL_LABELS[stats.tool] ?? stats.tool}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{stats.total}</TableCell>
                    <TableCell className="text-right tabular-nums">{stats.completed}</TableCell>
                    <TableCell className="text-right tabular-nums">{stats.failed}</TableCell>
                    <TableCell className="text-right tabular-nums">{stats.denied}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {stats.waiting_approval}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Section>
        <Section title="Approvals" description="Human decisions the run waited for.">
          {report.approvals.length === 0 ? (
            <p className="text-sm text-muted-foreground">No approval was requested.</p>
          ) : (
            <ul className="space-y-1.5 text-sm" aria-label="Approvals">
              {report.approvals.map((approval) => (
                <li
                  key={`${approval.approval_id}:${approval.tool}`}
                  className="flex flex-wrap items-center gap-2"
                >
                  <span>{TOOL_LABELS[approval.tool] ?? approval.tool}</span>
                  <Badge
                    variant={
                      approval.status === "completed"
                        ? "success"
                        : approval.status === "waiting_approval"
                          ? "warning"
                          : "destructive"
                    }
                  >
                    {approval.status.replaceAll("_", " ")}
                  </Badge>
                  <Link
                    to={approvalHref(approval.approval_id)}
                    className="text-xs underline-offset-2 hover:underline"
                  >
                    Approval {shortId(approval.approval_id)}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Section title="Tests" description="The latest test run in the sandbox.">
          {tests ? (
            <dl className="grid grid-cols-2 gap-2 text-sm" aria-label="Test summary">
              {(
                [
                  ["Passed", tests.passed],
                  ["Failed", tests.failed],
                  ["Errors", tests.errors],
                  ["Skipped", tests.skipped],
                ] as const
              ).map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">No test run was recorded.</p>
          )}
        </Section>
        <Section title="Security scan" description="The latest Bandit scan in the sandbox.">
          {security ? (
            <dl className="grid grid-cols-2 gap-2 text-sm" aria-label="Security summary">
              {SEVERITIES.map((severity) => (
                <div key={severity}>
                  <dt className="text-xs text-muted-foreground">{severity}</dt>
                  <dd className="tabular-nums">{security.counts?.[severity] ?? 0}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">No security scan was recorded.</p>
          )}
        </Section>
        <Section title="Diff" description="Statistics of the latest diff.">
          {report.diff_stat ? (
            <pre className="max-h-48 overflow-auto font-mono text-[11px] whitespace-pre-wrap">
              {report.diff_stat}
            </pre>
          ) : (
            <p className="text-sm text-muted-foreground">No diff was recorded.</p>
          )}
        </Section>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Section title="Pull requests">
          {report.pull_requests.length === 0 ? (
            <p className="text-sm text-muted-foreground">No pull request was opened.</p>
          ) : (
            <ul className="space-y-2 text-sm" aria-label="Pull requests">
              {report.pull_requests.map((pull, index) => (
                <li key={`${str(pull.number)}:${index}`} className="space-y-0.5">
                  <p className="flex flex-wrap items-center gap-2">
                    <GitPullRequestIcon className="size-4 text-success" />
                    <span className="font-medium">#{str(pull.number, "?")}</span>
                    {typeof pull.title === "string" && <span>{pull.title}</span>}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {typeof pull.branch === "string" && (
                      <>
                        branch <span className="font-mono">{pull.branch}</span>
                      </>
                    )}
                    {typeof pull.base === "string" && (
                      <>
                        {" "}
                        → <span className="font-mono">{pull.base}</span>
                      </>
                    )}
                  </p>
                  {typeof pull.url === "string" &&
                    (isHttp(pull.url) ? (
                      <a
                        href={pull.url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="font-mono text-xs underline-offset-2 hover:underline"
                      >
                        {pull.url}
                      </a>
                    ) : (
                      <p className="font-mono text-xs">{pull.url}</p>
                    ))}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="Artifacts">
          {report.artifacts.length === 0 ? (
            <p className="text-sm text-muted-foreground">No artifact was saved.</p>
          ) : (
            <ul className="space-y-1 text-sm" aria-label="Report artifacts">
              {report.artifacts.map((artifact) => (
                <li key={artifact.id} className="flex items-center gap-1.5">
                  <FileTextIcon className="size-4 text-muted-foreground" /> {artifact.title}
                  <Badge variant="outline">{artifact.kind}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <Section
        title="Audit actions"
        description="Audit events the agent engine recorded for the tree."
        flush
      >
        {audit.length === 0 ? (
          <Empty>No audit event was recorded.</Empty>
        ) : (
          <Table aria-label="Audit actions">
            <TableBody>
              {audit.map(([action, count]) => (
                <TableRow key={action}>
                  <TableCell className="font-mono text-xs">{action}</TableCell>
                  <TableCell className="text-right tabular-nums">{count}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>
    </div>
  );
}
