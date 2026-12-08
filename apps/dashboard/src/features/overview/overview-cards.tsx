import {
  ActivityIcon,
  ArrowUpRightIcon,
  CheckCircle2Icon,
  CircleIcon,
  ListTreeIcon,
  ServerIcon,
  StampIcon,
} from "lucide-react";
import type * as React from "react";
import { Link } from "react-router";

import { OutcomeBadge } from "@/components/common/badges";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { STATUS_LABELS } from "@/features/agents/labels";
import { fillDays } from "@/features/llm-usage/labels";
import { formatUsd } from "@/features/models/labels";
import { useOrg } from "@/features/organizations/org-context";
import type { OverviewData } from "@/features/overview/overview-data";
import { CountUp, Meter, Sparkline } from "@/features/overview/visuals";
import type { ExecutionStatus } from "@/lib/api/agents";
import type { Workspace } from "@/lib/api/types";
import { localeTag, useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const delay = (ms: number) => ({ animationDelay: `${ms}ms` });

/** Axis maximum: the next of 1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8 × 10ⁿ at or above `value`. */
function axisMax(value: number): number {
  if (value <= 10) return 10;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const step = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((s) => s * magnitude >= value) ?? 10;
  return step * magnitude;
}

function CardLink({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <Link
      to={to}
      className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
    >
      {children} <ArrowUpRightIcon className="size-3.5" />
    </Link>
  );
}

/* ------------------------------------------------------------------ KPIs */

function Kpi({
  label,
  dot,
  value,
  footer,
  index,
}: {
  label: string;
  dot?: string;
  value: React.ReactNode;
  footer?: React.ReactNode;
  index: number;
}) {
  return (
    <div
      className="flex min-w-0 nx-rise flex-col rounded-xl border bg-card p-4 shadow-card"
      style={delay(200 + index * 70)}
    >
      <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        {dot && <span className={cn("size-1.5 rounded-full", dot)} />}
        {label}
      </p>
      <div className="mt-2 text-[28px] leading-9 font-semibold tracking-[-0.02em] tabular-nums">
        {value}
      </div>
      {footer && <div className="mt-auto pt-2 text-xs text-muted-foreground">{footer}</div>}
    </div>
  );
}

export function KpiStrip({ data }: { data: OverviewData }) {
  const { t, tp, number } = useI18n();
  const muted = (text: string) => (
    <span className="text-base font-normal text-muted-foreground">{text}</span>
  );
  const state = (allowed: boolean, query: { isPending: boolean; isError: boolean }) =>
    !allowed ? (
      muted(t("No access"))
    ) : query.isError ? (
      muted(t("Unavailable"))
    ) : query.isPending ? (
      <Skeleton className="h-8 w-16" />
    ) : null;

  const running = data.running.data?.count ?? 0;
  const total = data.recent.data?.count;
  const pending = data.approvals.data?.count ?? 0;
  const usage = data.usage.data;
  const days = usage ? fillDays(usage.by_day, usage.since) : [];
  const budget = data.budgets.data?.find((item) => item.enabled && item.scope === "organization");

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Kpi
        index={0}
        label={t("Running now")}
        dot={running > 0 ? "bg-signal-dot" : "bg-muted-foreground/40"}
        value={
          state(data.access.agents, data.running) ?? <CountUp value={running} format={number} />
        }
        footer={
          data.access.agents && total !== undefined
            ? tp(total, "{count} run in this workspace", "{count} runs in this workspace")
            : undefined
        }
      />
      <Kpi
        index={1}
        label={t("Waiting on a person")}
        dot={pending > 0 ? "bg-amber-dot" : "bg-muted-foreground/40"}
        value={
          state(data.approvals.enabled, data.approvals) ?? (
            <span className={cn(pending > 0 && "text-amber")}>
              <CountUp value={pending} format={number} />
            </span>
          )
        }
        footer={data.approvals.enabled ? t("Approval requests") : undefined}
      />
      <Kpi
        index={2}
        label={t("Gateway requests · 7 days")}
        dot="bg-iris-dot"
        value={
          state(data.access.usage, data.usage) ?? (
            <CountUp value={usage?.totals.requests ?? 0} format={number} />
          )
        }
        footer={
          usage && (
            <span className="flex items-end gap-3">
              <span className="shrink-0">
                {tp(usage.totals.errors, "{count} failed", "{count} failed")}
              </span>
              <Sparkline values={days.map((day) => day.requests)} className="h-6" />
            </span>
          )
        }
      />
      <Kpi
        index={3}
        label={t("Spend · 7 days")}
        value={state(data.access.usage, data.usage) ?? formatUsd(usage?.totals.cost_usd)}
        footer={
          usage &&
          (budget ? (
            <span className="block space-y-1.5">
              <span className="flex justify-between gap-2">
                <span>{t("Budget ({period})", { period: t(budget.period) })}</span>
                <span className="tabular-nums">
                  {formatUsd(budget.spent_usd)} / {formatUsd(budget.limit_usd)}
                </span>
              </span>
              <Meter
                value={Number(budget.spent_usd)}
                max={Number(budget.limit_usd)}
                label={t("Budget used")}
              />
            </span>
          ) : (
            t("{amount} estimated for local models", {
              amount: formatUsd(usage.totals.estimated_cost_usd),
            })
          ))
        }
      />
    </div>
  );
}

/* --------------------------------------------------------------- Traffic */

export function TrafficCard({ data }: { data: OverviewData }) {
  const { t, number, locale } = useI18n();
  const { orgPath } = useOrg();
  const usage = data.usage.data;
  const days = usage ? fillDays(usage.by_day, usage.since) : [];
  const max = axisMax(Math.max(...days.map((day) => day.requests), 1));
  const weekday = new Intl.DateTimeFormat(localeTag(locale), {
    weekday: "short",
    timeZone: "UTC",
  });

  return (
    <Card className="nx-rise lg:col-span-2" style={delay(320)}>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>{t("Gateway traffic")}</CardTitle>
          <CardDescription>
            {t("Requests per UTC day through the LLM gateway, last 7 days.")}
          </CardDescription>
        </div>
        {data.access.usage && <CardLink to={orgPath("llm-usage")}>{t("LLM usage")}</CardLink>}
      </CardHeader>
      <CardContent>
        {!data.access.usage ? (
          <EmptyState
            icon={ActivityIcon}
            title={t("Usage is restricted")}
            description={t("Viewing gateway usage requires the usage:read permission.")}
            className="py-8"
          />
        ) : data.usage.isPending ? (
          <Skeleton className="h-48" />
        ) : data.usage.isError ? (
          <ErrorState error={data.usage.error} onRetry={() => void data.usage.refetch()} />
        ) : (
          <figure>
            <div className="relative flex h-48 items-end gap-2 border-b border-line pb-px sm:gap-4">
              {[0.5, 1].map((line) => (
                <span
                  key={line}
                  aria-hidden="true"
                  className="absolute inset-x-0 border-t border-dashed border-chart-grid"
                  style={{ bottom: `${line * 100}%` }}
                >
                  <span className="absolute -top-2.5 right-0 bg-card pl-1 font-mono text-[10px] text-muted-foreground">
                    {number(max * line)}
                  </span>
                </span>
              ))}
              {days.map((day, index) => {
                const ok = day.requests - day.errors;
                const today = index === days.length - 1;
                return (
                  <div
                    key={day.key}
                    className="group relative flex h-full flex-1 flex-col justify-end"
                  >
                    <div
                      className="flex nx-grow flex-col justify-end overflow-hidden rounded-t-[5px]"
                      style={{
                        height: `${(day.requests / max) * 100}%`,
                        ...delay(380 + index * 50),
                      }}
                    >
                      {day.errors > 0 && (
                        <div
                          className="bg-red-dot"
                          style={{ height: `${(day.errors / Math.max(day.requests, 1)) * 100}%` }}
                        />
                      )}
                      <div
                        className={cn("flex-1", today ? "bg-signal-dot" : "bg-chart-1")}
                        style={{ minHeight: ok > 0 ? 2 : 0 }}
                      />
                    </div>
                    <span className="pointer-events-none absolute -top-7 left-1/2 hidden -translate-x-1/2 rounded-md border bg-popover px-1.5 py-0.5 font-mono text-[10.5px] whitespace-nowrap shadow-pop group-hover:block">
                      {number(day.requests)}
                    </span>
                  </div>
                );
              })}
            </div>
            <div className="mt-2 flex gap-2 sm:gap-4">
              {days.map((day, index) => (
                <span
                  key={day.key}
                  className={cn(
                    "flex-1 text-center font-mono text-[10.5px] text-muted-foreground",
                    index === days.length - 1 && "font-medium text-foreground",
                  )}
                >
                  {index === days.length - 1
                    ? t("Today")
                    : weekday.format(new Date(`${day.key}T00:00:00Z`))}
                </span>
              ))}
            </div>
            <figcaption className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-[2px] bg-chart-1" />
                {t("Successful")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-[2px] bg-signal-dot" />
                {t("Today")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-2 rounded-[2px] bg-red-dot" />
                {t("Errors")}
              </span>
              {usage?.totals.avg_latency_ms != null && (
                <span className="ml-auto font-mono">
                  {t("Average latency {ms} ms", {
                    ms: number(Math.round(usage.totals.avg_latency_ms)),
                  })}
                </span>
              )}
            </figcaption>
          </figure>
        )}
      </CardContent>
    </Card>
  );
}

/* ---------------------------------------------------------------- Health */

const CIRCUIT_TONE = {
  closed: "bg-signal-dot",
  half_open: "bg-amber-dot",
  open: "bg-red-dot",
} as const;
const CIRCUIT_LABEL = { closed: "Healthy", half_open: "Recovering", open: "Failing" } as const;

export function HealthCard({ data }: { data: OverviewData }) {
  const { t, relative } = useI18n();
  const health = data.health;
  const providers = data.modelHealth.data?.providers.filter((provider) => provider.enabled) ?? [];
  return (
    <Card className="nx-rise" style={delay(380)}>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>{t("System health")}</CardTitle>
          <CardDescription>{t("Control plane dependencies and model providers.")}</CardDescription>
        </div>
      </CardHeader>
      <CardContent>
        {health.isPending ? (
          <div className="space-y-2">
            <Skeleton className="h-10" />
            <Skeleton className="h-10" />
          </div>
        ) : health.isError ? (
          <ErrorState error={health.error} onRetry={() => void health.refetch()} />
        ) : (
          <ul className="divide-y">
            {Object.entries(health.data.components).map(([name, component]) => (
              <li key={name} className="flex items-center gap-3 py-2.5">
                <ServerIcon className="size-4 text-muted-foreground" />
                <span className="flex-1 text-[13px] capitalize">{t(name)}</span>
                {component.latency_ms !== undefined && (
                  <span className="font-mono text-xs text-muted-foreground">
                    {component.latency_ms} ms
                  </span>
                )}
                <span
                  className={cn(
                    "size-2 rounded-full",
                    component.status === "up"
                      ? "bg-signal-dot"
                      : component.status === "degraded"
                        ? "bg-amber-dot"
                        : "bg-red-dot",
                  )}
                  title={component.error}
                />
              </li>
            ))}
            {providers.map((provider) => {
              const state = provider.circuit.state ?? "closed";
              return (
                <li key={provider.id} className="flex items-center gap-3 py-2.5">
                  <span className="flex size-4 items-center justify-center font-mono text-[10px] text-muted-foreground">
                    AI
                  </span>
                  <span className="min-w-0 flex-1 truncate text-[13px]">{provider.name}</span>
                  <span className="text-xs text-muted-foreground">{t(CIRCUIT_LABEL[state])}</span>
                  <span className={cn("size-2 rounded-full", CIRCUIT_TONE[state])} />
                </li>
              );
            })}
            <li className="pt-2.5 font-mono text-[11px] text-muted-foreground">
              v{health.data.version} ·{" "}
              {t("Checked {time}", { time: relative(health.data.checked_at) })}
            </li>
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------ Executions */

const STATUS_TONE: Partial<Record<ExecutionStatus, string>> = {
  RUNNING: "border-signal-line bg-signal-tint text-signal",
  RETRYING: "border-signal-line bg-signal-tint text-signal",
  WAITING_FOR_TOOL: "border-iris-line bg-iris-tint text-iris",
  WAITING_FOR_APPROVAL: "border-amber-line bg-amber-tint text-amber",
  PAUSED: "border-amber-line bg-amber-tint text-amber",
  FAILED: "border-red/30 bg-red-tint text-red",
  TIMED_OUT: "border-red/30 bg-red-tint text-red",
};

export function StatusPill({ status }: { status: ExecutionStatus }) {
  const { t } = useI18n();
  const live = status === "RUNNING" || status === "RETRYING";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] font-medium whitespace-nowrap",
        STATUS_TONE[status] ?? "border-border bg-muted text-muted-foreground",
      )}
    >
      <span className={cn("relative size-1.5 rounded-full bg-current")}>
        {live && <span className="absolute inset-0 nx-ping rounded-full bg-current" />}
      </span>
      {t(STATUS_LABELS[status])}
    </span>
  );
}

export function ExecutionsCard({ data, workspace }: { data: OverviewData; workspace: Workspace }) {
  const { t, number, relative } = useI18n();
  const { orgPath } = useOrg();
  const executions = data.recent;
  return (
    <Card className="nx-rise lg:col-span-2" style={delay(440)}>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>{t("Recent executions")}</CardTitle>
          <CardDescription>
            {t("Agent runs in {workspace}, newest first.", { workspace: workspace.name })}
          </CardDescription>
        </div>
        {data.access.agents && (
          <CardLink to={orgPath(`w/${workspace.slug}/executions`)}>{t("All executions")}</CardLink>
        )}
      </CardHeader>
      <CardContent>
        {!data.access.agents ? (
          <EmptyState
            icon={ListTreeIcon}
            title={t("Executions are restricted")}
            description={t("Viewing agent runs requires the agent:read permission.")}
            className="py-8"
          />
        ) : executions.isPending ? (
          <div className="space-y-2">
            {Array.from({ length: 4 }, (_, index) => (
              <Skeleton key={index} className="h-10" />
            ))}
          </div>
        ) : executions.isError ? (
          <ErrorState error={executions.error} onRetry={() => void executions.refetch()} />
        ) : executions.data.results.length === 0 ? (
          <EmptyState
            icon={ListTreeIcon}
            title={t("No runs yet")}
            description={t("Run an agent to see its trace here.")}
            className="py-8"
          />
        ) : (
          <ul className="-mx-2">
            {executions.data.results.map((execution) => (
              <li key={execution.id}>
                <Link
                  to={orgPath(`w/${workspace.slug}/executions/${execution.id}`)}
                  className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 rounded-lg px-2 py-2.5 transition-colors hover:bg-accent sm:grid-cols-[8.5rem_minmax(0,1fr)_5rem_5rem]"
                >
                  <StatusPill status={execution.status} />
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium">
                      {execution.agent_key}
                    </span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {execution.task}
                    </span>
                  </span>
                  <span className="hidden text-right font-mono text-xs text-muted-foreground sm:block">
                    {t("{count} tok", { count: number(execution.tokens_used) })}
                  </span>
                  <span className="text-right text-xs text-muted-foreground">
                    {relative(execution.created_at)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ------------------------------------------------------------- Approvals */

export function ApprovalsCard({ data }: { data: OverviewData }) {
  const { t, relative } = useI18n();
  const { orgPath } = useOrg();
  const approvals = data.approvals;
  return (
    <Card className="nx-rise" style={delay(500)}>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>{t("Needs your decision")}</CardTitle>
          <CardDescription>{t("Actions paused until someone approves them.")}</CardDescription>
        </div>
        {approvals.enabled && <CardLink to={orgPath("approvals")}>{t("Queue")}</CardLink>}
      </CardHeader>
      <CardContent>
        {!approvals.enabled ? (
          <EmptyState
            icon={StampIcon}
            title={t("Approvals are restricted")}
            description={t("Viewing approval requests requires the approval:read permission.")}
            className="py-8"
          />
        ) : approvals.isPending ? (
          <div className="space-y-2">
            <Skeleton className="h-20" />
            <Skeleton className="h-20" />
          </div>
        ) : approvals.isError ? (
          <ErrorState error={approvals.error} onRetry={() => void approvals.refetch()} />
        ) : approvals.data.results.length === 0 ? (
          <EmptyState
            icon={CheckCircle2Icon}
            title={t("Nothing is waiting")}
            description={t("New requests appear here as soon as an agent or workflow asks.")}
            className="py-8"
          />
        ) : (
          <ul className="space-y-2">
            {approvals.data.results.map((request) => (
              <li key={request.id}>
                <Link
                  to={orgPath(`approvals/${request.id}`)}
                  className="block rounded-xl border border-amber-line bg-amber-tint/50 p-3 transition-[border-color,transform] duration-200 hover:-translate-y-0.5 hover:border-amber-dot"
                >
                  <span className="flex items-center gap-2">
                    <span className="size-1.5 rounded-full bg-amber-dot" />
                    <span className="min-w-0 flex-1 truncate font-mono text-[12.5px] font-medium">
                      {request.tool}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {relative(request.created_at)}
                    </span>
                  </span>
                  <span className="mt-1 block truncate text-xs text-muted-foreground">
                    {request.target_resource || request.expected_effects}
                  </span>
                  <span className="mt-2 flex items-center justify-between text-xs">
                    <span className="truncate text-muted-foreground">
                      {request.requested_by.label}
                    </span>
                    <span className="font-medium text-amber">{t("Review")}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ----------------------------------------------------------------- Audit */

export function AuditCard({ data }: { data: OverviewData }) {
  const { t, relative } = useI18n();
  const { orgPath, organization } = useOrg();
  const audit = data.audit;
  return (
    <Card className="nx-rise lg:col-span-2" style={delay(560)}>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>{t("Audit trail")}</CardTitle>
          <CardDescription>
            {t("Latest audit events in {organization}.", { organization: organization.name })}
          </CardDescription>
        </div>
        {data.access.audit && <CardLink to={orgPath("audit")}>{t("View audit log")}</CardLink>}
      </CardHeader>
      <CardContent>
        {!data.access.audit ? (
          <EmptyState
            icon={ActivityIcon}
            title={t("Activity is restricted")}
            description={t("Viewing audit events requires the audit:read permission.")}
            className="py-8"
          />
        ) : audit.isPending ? (
          <div className="space-y-2">
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} className="h-9" />
            ))}
          </div>
        ) : audit.isError ? (
          <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />
        ) : audit.data.results.length === 0 ? (
          <EmptyState icon={ActivityIcon} title={t("No activity yet")} className="py-8" />
        ) : (
          <ul className="divide-y">
            {audit.data.results.map((event) => (
              <li key={event.id} className="flex items-center gap-3 py-2.5">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-mono text-[12.5px]">{event.action}</span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {event.actor.label || event.actor.type}
                  </span>
                </span>
                <OutcomeBadge value={event.outcome} />
                <span className="w-24 shrink-0 text-right text-xs text-muted-foreground">
                  {relative(event.occurred_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

/* ----------------------------------------------------------------- Setup */

export function SetupCard({ data }: { data: OverviewData }) {
  const { t, tp } = useI18n();
  const { organization, orgPath, workspaces } = useOrg();
  const checklist = [
    { label: "Create your organization", done: true, to: orgPath("settings/organization") },
    { label: "Invite a teammate", done: organization.member_count > 1, to: orgPath("members") },
    {
      label: "Create an API key",
      done: (data.apiKeys.data?.count ?? 0) > 0,
      to: orgPath("settings/api-keys"),
    },
    {
      label: "Add another workspace",
      done: organization.workspace_count > 1,
      to: orgPath("workspaces"),
    },
  ];
  const completed = checklist.filter((item) => item.done).length;
  const roles = organization.my_roles;
  const permissions = data.detail.data?.my_permissions ?? [];

  return (
    <Card className="nx-rise" style={delay(620)}>
      {completed < checklist.length ? (
        <>
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>{t("Getting started")}</CardTitle>
              <CardDescription>
                {t("{done} of {total} complete", { done: completed, total: checklist.length })}
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <Meter value={completed} max={checklist.length} label={t("Setup progress")} />
            <ul className="mt-4 space-y-1">
              {checklist.map((item) => (
                <li key={item.label}>
                  <Link
                    to={item.to}
                    className="flex items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] hover:bg-accent"
                  >
                    {item.done ? (
                      <CheckCircle2Icon className="size-4 text-signal" />
                    ) : (
                      <CircleIcon className="size-4 text-muted-foreground" />
                    )}
                    <span className={cn(item.done && "text-muted-foreground line-through")}>
                      {t(item.label)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </CardContent>
        </>
      ) : (
        <>
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>{t("Your access")}</CardTitle>
              <CardDescription>
                {tp(
                  permissions.length,
                  "{count} permission in this workspace",
                  "{count} permissions in this workspace",
                )}
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            <ul className="space-y-1.5 text-[13px]">
              {roles.length === 0 && (
                <li className="text-muted-foreground">{t("No organization-wide roles.")}</li>
              )}
              {roles.map((role) => (
                <li key={role.id} className="flex items-center justify-between gap-2">
                  <span className="truncate">{t(role.role_name)}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {role.scope_type === "organization"
                      ? t("Organization-wide")
                      : (workspaces.find((item) => item.id === role.workspace_id)?.name ??
                        t("Workspace"))}
                  </span>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-1">
              {permissions.slice(0, 18).map((permission) => (
                <code
                  key={permission}
                  className="rounded border bg-muted/60 px-1.5 py-0.5 font-mono text-[10.5px]"
                >
                  {permission}
                </code>
              ))}
              {permissions.length > 18 && (
                <span className="px-1 text-[11px] text-muted-foreground">
                  +{permissions.length - 18}
                </span>
              )}
            </div>
          </CardContent>
        </>
      )}
    </Card>
  );
}
