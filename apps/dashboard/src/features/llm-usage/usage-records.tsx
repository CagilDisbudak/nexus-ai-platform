import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ListIcon } from "lucide-react";
import { useState } from "react";

import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { SimulatedBadge } from "@/features/models/gateway-badges";
import { COST_BASIS_LABELS, formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import { gatewayApi, gatewayKeys, type UsageFilters } from "@/lib/api/gateway";
import type { UserSummary, Workspace } from "@/lib/api/types";
import { cn, formatDateTime, formatRelative, shortId } from "@/lib/utils";

const PAGE_SIZE = 25;
const ALL = "all";

/** Individual requests, newest first, filtered by status and model (paginated by the gateway). */
export function UsageRecords({
  organizationId,
  workspaceId,
  days,
  workspaces,
  modelAliases,
  members,
}: {
  organizationId: string;
  /** Scope set by the page-level workspace filter. */
  workspaceId?: string;
  /** The page's period, so the table lists the same requests as the summary. */
  days: number;
  workspaces: Workspace[];
  modelAliases: string[];
  members: UserSummary[] | null;
}) {
  const [status, setStatus] = useState<typeof ALL | "success" | "error">(ALL);
  const [model, setModel] = useState(ALL);
  const [offset, setOffset] = useState(0);
  const filters: UsageFilters = {
    workspace_id: workspaceId,
    days,
    model_alias: model === ALL ? undefined : model,
    status: status === ALL ? undefined : status,
    limit: PAGE_SIZE,
    offset,
  };
  const records = useQuery({
    queryKey: gatewayKeys.usage(organizationId, filters),
    queryFn: () => gatewayApi.usage(organizationId, filters),
    placeholderData: keepPreviousData,
  });
  const workspaceName = (id: string) =>
    workspaces.find((workspace) => workspace.id === id)?.name ?? shortId(id);
  const userLabel = (id: string) =>
    members?.find((member) => member.id === id)?.email ?? shortId(id);
  const count = records.data?.count ?? 0;
  const period = days === 1 ? "in the last 24 hours" : `in the last ${days} days`;

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex-col gap-3 sm:flex-row sm:items-end">
        <div className="space-y-1">
          <CardTitle>Requests</CardTitle>
          <CardDescription>Every gateway request {period}, newest first.</CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <Select
            value={status}
            onValueChange={(value) => {
              setStatus(value as typeof status);
              setOffset(0);
            }}
          >
            <SelectTrigger className="w-36" aria-label="Filter by status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All statuses</SelectItem>
              <SelectItem value="success">Succeeded</SelectItem>
              <SelectItem value="error">Failed</SelectItem>
            </SelectContent>
          </Select>
          <Select
            value={model}
            onValueChange={(value) => {
              setModel(value);
              setOffset(0);
            }}
          >
            <SelectTrigger className="w-44" aria-label="Filter by model">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All models</SelectItem>
              {modelAliases.map((alias) => (
                <SelectItem key={alias} value={alias}>
                  {alias}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      {records.isPending ? (
        <TableSkeleton rows={5} columns={6} />
      ) : records.isError ? (
        <ErrorState error={records.error} onRetry={() => void records.refetch()} className="m-4" />
      ) : records.data.results.length === 0 ? (
        <EmptyState
          icon={ListIcon}
          title="No requests match"
          description="Requests from the Playground, SDKs, and API keys appear here."
          className="m-4 border-0"
        />
      ) : (
        <>
          <div className={cn(records.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Time</TableHead>
                  <TableHead>Model</TableHead>
                  <TableHead>Workspace</TableHead>
                  <TableHead>User</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Tokens in / out</TableHead>
                  <TableHead className="text-right">Cost</TableHead>
                  <TableHead className="text-right">Latency</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {records.data.results.map((record) => (
                  <TableRow key={record.id}>
                    <TableCell
                      className="whitespace-nowrap text-muted-foreground"
                      title={formatDateTime(record.created_at)}
                    >
                      {formatRelative(record.created_at)}
                    </TableCell>
                    <TableCell>
                      <p className="font-mono text-[12.5px]">{record.model_alias ?? "—"}</p>
                      <div className="mt-0.5 flex flex-wrap gap-1">
                        {record.simulated && <SimulatedBadge />}
                        {record.streamed && <Badge variant="outline">Streamed</Badge>}
                        {record.fallback_from && (
                          <Badge variant="info">Fallback from {record.fallback_from}</Badge>
                        )}
                        {record.attempts > 1 && (
                          <Badge variant="outline">{record.attempts} attempts</Badge>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {workspaceName(record.workspace_id)}
                    </TableCell>
                    <TableCell className="max-w-48 truncate text-muted-foreground">
                      {userLabel(record.user_id)}
                      {record.api_key_id && <span className="block text-xs">via API key</span>}
                    </TableCell>
                    <TableCell>
                      {record.status === "success" ? (
                        <Badge variant="success">Succeeded</Badge>
                      ) : (
                        <div className="space-y-0.5">
                          <Badge variant="destructive">Failed</Badge>
                          {record.error_type && (
                            <p className="font-mono text-[11px] text-muted-foreground">
                              {record.error_type}
                            </p>
                          )}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="text-right whitespace-nowrap tabular-nums">
                      {record.usage_estimated && (
                        <span title="Estimated by the gateway" className="text-muted-foreground">
                          ≈{" "}
                        </span>
                      )}
                      {formatTokens(record.input_tokens)} / {formatTokens(record.output_tokens)}
                    </TableCell>
                    <TableCell className="text-right whitespace-nowrap tabular-nums">
                      {formatUsd(record.cost_usd)}
                      <span className="block text-[11px] text-muted-foreground">
                        {COST_BASIS_LABELS[record.cost_basis]}
                      </span>
                    </TableCell>
                    <TableCell className="text-right whitespace-nowrap tabular-nums">
                      {formatMs(record.latency_ms)}
                      {record.time_to_first_token_ms !== null && (
                        <span className="block text-[11px] text-muted-foreground">
                          TTFT {formatMs(record.time_to_first_token_ms)}
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <div className="flex items-center justify-between gap-2 border-t px-5 py-3 text-xs text-muted-foreground">
            <span>
              {offset + 1}–{Math.min(offset + PAGE_SIZE, count)} of {count.toLocaleString("en")}
            </span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={offset === 0 || records.isFetching}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              >
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={offset + PAGE_SIZE >= count || records.isFetching}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </div>
          </div>
        </>
      )}
    </Card>
  );
}
