import { useQuery } from "@tanstack/react-query";
import { CpuIcon } from "lucide-react";
import type * as React from "react";
import { Link } from "react-router";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatUsd } from "@/features/models/labels";
import { useOrg } from "@/features/organizations/org-context";
import { gatewayApi, gatewayKeys } from "@/lib/api/gateway";

function Figure({
  label,
  loading,
  children,
}: {
  label: string;
  loading: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <div className="text-xl font-semibold tracking-tight">
        {loading ? <Skeleton className="h-7 w-16" /> : children}
      </div>
    </div>
  );
}

/** Live LLM gateway figures for the overview; rendered only for users with model or usage access. */
export function GatewayCard({ playgroundPath }: { playgroundPath: string | null }) {
  const { organization, can, orgPath } = useOrg();
  const canReadModels = can("model:read");
  const canReadUsage = can("usage:read");
  const models = useQuery({
    queryKey: gatewayKeys.models(organization.id),
    queryFn: () => gatewayApi.models(organization.id),
    enabled: canReadModels,
  });
  const summary = useQuery({
    queryKey: gatewayKeys.usageSummary(organization.id, 7),
    queryFn: () => gatewayApi.usageSummary(organization.id, { days: 7 }),
    enabled: canReadUsage,
  });
  const unavailable = (
    <span className="text-sm font-normal text-muted-foreground">Unavailable</span>
  );
  const restricted = <span className="text-sm font-normal text-muted-foreground">No access</span>;

  return (
    <Card>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle className="flex items-center gap-2">
            <CpuIcon className="size-4 text-muted-foreground" /> AI gateway
          </CardTitle>
          <CardDescription>Models and usage across {organization.name}.</CardDescription>
        </div>
        <div className="flex flex-wrap justify-end gap-x-3 gap-y-1 text-xs font-medium">
          {canReadModels && (
            <Link to={orgPath("model-providers")} className="text-primary hover:underline">
              Model providers
            </Link>
          )}
          {playgroundPath && (
            <Link to={playgroundPath} className="text-primary hover:underline">
              Playground
            </Link>
          )}
          {canReadUsage && (
            <Link to={orgPath("llm-usage")} className="text-primary hover:underline">
              LLM usage
            </Link>
          )}
        </div>
      </CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-3">
        <Figure label="Models configured" loading={canReadModels && models.isPending}>
          {!canReadModels ? (
            restricted
          ) : models.isError ? (
            unavailable
          ) : (
            <>
              {models.data?.length ?? 0}
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                {models.data?.filter((model) => model.enabled).length ?? 0} enabled
              </span>
            </>
          )}
        </Figure>
        <Figure label="Requests, last 7 days" loading={canReadUsage && summary.isPending}>
          {!canReadUsage ? (
            restricted
          ) : summary.isError ? (
            unavailable
          ) : (
            <>
              {(summary.data?.totals.requests ?? 0).toLocaleString("en")}
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                {summary.data?.totals.errors ?? 0} failed
              </span>
            </>
          )}
        </Figure>
        <Figure label="Cost, last 7 days" loading={canReadUsage && summary.isPending}>
          {!canReadUsage ? (
            restricted
          ) : summary.isError ? (
            unavailable
          ) : (
            <>
              {formatUsd(summary.data?.totals.cost_usd)}
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                provider · {formatUsd(summary.data?.totals.estimated_cost_usd)} est. local
              </span>
            </>
          )}
        </Figure>
      </CardContent>
    </Card>
  );
}
