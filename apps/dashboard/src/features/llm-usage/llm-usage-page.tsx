import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BarChart3Icon, ShieldAlertIcon } from "lucide-react";
import type * as React from "react";
import { useState } from "react";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { BudgetsPanel } from "@/features/llm-usage/budgets-panel";
import { DAY_OPTIONS, type DayOption } from "@/features/llm-usage/labels";
import { DailyRequestsChart, ModelBreakdown } from "@/features/llm-usage/usage-charts";
import { UsageRecords } from "@/features/llm-usage/usage-records";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import { useOrg } from "@/features/organizations/org-context";
import { api, queryKeys } from "@/lib/api/endpoints";
import { gatewayApi, gatewayKeys } from "@/lib/api/gateway";
import { cn } from "@/lib/utils";

const ALL = "all";

function Tile({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <Card>
      <CardContent className="space-y-1 pt-5">
        <p className="text-xs font-medium text-muted-foreground">{label}</p>
        <div className="text-2xl font-semibold tracking-tight">{value}</div>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </CardContent>
    </Card>
  );
}

export function LlmUsagePage() {
  const { organization, workspaces, can } = useOrg();
  const orgId = organization.id;
  const canRead = can("usage:read");
  const [days, setDays] = useState<DayOption>(7);
  const [workspace, setWorkspace] = useState(ALL);
  const workspaceId = workspace === ALL ? undefined : workspace;

  const summary = useQuery({
    queryKey: gatewayKeys.usageSummary(orgId, days, workspaceId),
    queryFn: () => gatewayApi.usageSummary(orgId, { days, workspace_id: workspaceId }),
    enabled: canRead,
    placeholderData: keepPreviousData,
  });
  const members = useQuery({
    queryKey: [...queryKeys.membersRoot(orgId), "directory"],
    queryFn: () => api.members(orgId, { limit: 200 }),
    enabled: canRead && can("member:read"),
    select: (page) => page.results.map((member) => member.user),
  });
  const models = useQuery({
    queryKey: gatewayKeys.models(orgId),
    queryFn: () => gatewayApi.models(orgId),
    enabled: canRead && can("model:read"),
  });

  if (!canRead) {
    return (
      <>
        <PageHeader title="LLM usage" />
        <EmptyState
          icon={ShieldAlertIcon}
          title="Usage data is restricted"
          description="Viewing LLM usage requires the usage:read permission."
        />
      </>
    );
  }

  const memberList = members.data ?? null;
  const aliases = Array.from(
    new Set([
      ...(models.data ?? []).map((model) => model.alias),
      ...(summary.data?.by_model ?? [])
        .map((bucket) => bucket.key)
        .filter((key) => key !== "(none)"),
    ]),
  ).sort();
  const totals = summary.data?.totals;
  const errorRate = totals && totals.requests > 0 ? (totals.errors / totals.requests) * 100 : 0;

  return (
    <>
      <PageHeader
        title="LLM usage"
        description="Requests, tokens, cost, and latency recorded by the NexusAI gateway. Provider prices and operational estimates for local models are reported separately and never mixed."
      />

      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Period" className="inline-flex rounded-md border p-0.5">
          {DAY_OPTIONS.map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={days === option}
              onClick={() => setDays(option)}
              className={cn(
                "rounded-[5px] px-3 py-1 text-sm transition-colors",
                days === option
                  ? "bg-secondary font-medium text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {option === 1 ? "24 hours" : `${option} days`}
            </button>
          ))}
        </div>
        <Select value={workspace} onValueChange={setWorkspace}>
          <SelectTrigger className="w-52" aria-label="Filter by workspace">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All workspaces</SelectItem>
            {workspaces.map((item) => (
              <SelectItem key={item.id} value={item.id}>
                {item.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {summary.isPending ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }, (_, index) => (
            <Skeleton key={index} className="h-28 rounded-xl" />
          ))}
        </div>
      ) : summary.isError ? (
        <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />
      ) : (
        <div
          className={cn("space-y-4", summary.isPlaceholderData && "opacity-60 transition-opacity")}
        >
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <Tile
              label="Requests"
              value={summary.data.totals.requests.toLocaleString("en")}
              hint={`${summary.data.totals.errors} failed (${errorRate.toFixed(errorRate > 0 && errorRate < 1 ? 1 : 0)}%)`}
            />
            <Tile
              label="Tokens"
              value={formatTokens(
                summary.data.totals.input_tokens + summary.data.totals.output_tokens,
              )}
              hint={`${formatTokens(summary.data.totals.input_tokens)} in · ${formatTokens(summary.data.totals.output_tokens)} out`}
            />
            <Tile
              label="Provider cost"
              value={formatUsd(summary.data.totals.cost_usd)}
              hint="Billed by external providers"
            />
            <Tile
              label="Estimated local cost"
              value={formatUsd(summary.data.totals.estimated_cost_usd)}
              hint="Operational estimate, not billed"
            />
            <Tile
              label="Average latency"
              value={formatMs(summary.data.totals.avg_latency_ms)}
              hint="Successful requests"
            />
          </div>

          <div className="grid gap-4 xl:grid-cols-5">
            <Card className="xl:col-span-3">
              <CardHeader>
                <div className="space-y-1">
                  <CardTitle>Requests per day</CardTitle>
                  <CardDescription>
                    {days === 1 ? "Last 24 hours" : `Last ${days} days`}, by UTC calendar day.
                  </CardDescription>
                </div>
              </CardHeader>
              <CardContent>
                {summary.data.totals.requests === 0 ? (
                  <EmptyState
                    icon={BarChart3Icon}
                    title="No requests in this period"
                    description="Send a message from the Playground to see usage here."
                    className="py-10"
                  />
                ) : (
                  <DailyRequestsChart buckets={summary.data.by_day} since={summary.data.since} />
                )}
              </CardContent>
            </Card>
            <div className="xl:col-span-2">
              {can("model:read") ? (
                <BudgetsPanel
                  organizationId={orgId}
                  canConfigure={can("model:configure")}
                  members={memberList}
                />
              ) : (
                <Card>
                  <CardHeader>
                    <CardTitle>Budgets</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <p className="text-sm text-muted-foreground">
                      Viewing budgets requires the model:read permission.
                    </p>
                  </CardContent>
                </Card>
              )}
            </div>
          </div>

          <Card className="overflow-hidden">
            <CardHeader>
              <div className="space-y-1">
                <CardTitle>By model</CardTitle>
                <CardDescription>Ranked by requests in the selected period.</CardDescription>
              </div>
            </CardHeader>
            {summary.data.by_model.length === 0 ? (
              <CardContent>
                <p className="text-sm text-muted-foreground">No model was used in this period.</p>
              </CardContent>
            ) : (
              <ModelBreakdown buckets={summary.data.by_model} />
            )}
          </Card>
        </div>
      )}

      <UsageRecords
        key={`${workspace}:${days}`}
        organizationId={orgId}
        workspaceId={workspaceId}
        days={days}
        workspaces={workspaces}
        modelAliases={aliases}
        members={memberList}
      />
    </>
  );
}
