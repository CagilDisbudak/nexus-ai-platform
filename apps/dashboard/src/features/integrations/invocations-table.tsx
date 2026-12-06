import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { HistoryIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Pager } from "@/components/common/pager";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { INVOCATION_STATUS_VARIANTS } from "@/features/integrations/labels";
import { RiskBadge } from "@/features/integrations/parts";
import { useOrg } from "@/features/organizations/org-context";
import { integrationKeys, integrationsApi } from "@/lib/api/integrations";
import type { Workspace } from "@/lib/api/types";
import { formatDateTime, formatRelative, shortId } from "@/lib/utils";

const PAGE_SIZE = 25;

/** Audited tool calls in the workspace, newest first (outputs are never stored). */
export function InvocationsTable({ workspace }: { workspace: Workspace }) {
  const { orgPath } = useOrg();
  const [offset, setOffset] = useState(0);
  const invocations = useQuery({
    queryKey: integrationKeys.invocations(workspace.id, offset),
    queryFn: () => integrationsApi.invocations(workspace.id, { limit: PAGE_SIZE, offset }),
    placeholderData: keepPreviousData,
  });

  return (
    <Card className="overflow-hidden">
      {invocations.isPending ? (
        <TableSkeleton rows={5} columns={6} />
      ) : invocations.isError ? (
        <ErrorState
          error={invocations.error}
          onRetry={() => void invocations.refetch()}
          className="m-4"
        />
      ) : invocations.data.results.length === 0 ? (
        <EmptyState
          icon={HistoryIcon}
          title="No tool calls yet"
          description="Calls from people, API keys, and agents appear here with their policy outcome."
          className="m-4 border-0"
        />
      ) : (
        <>
          <Table aria-label="Invocation history">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Tool</TableHead>
                <TableHead>Outcome</TableHead>
                <TableHead>Caller</TableHead>
                <TableHead>Links</TableHead>
                <TableHead className="text-right">Duration</TableHead>
                <TableHead>When</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {invocations.data.results.map((invocation) => (
                <TableRow key={invocation.id}>
                  <TableCell>
                    <p className="font-mono text-xs">{invocation.tool}</p>
                    <RiskBadge value={invocation.risk_category} className="mt-1" />
                  </TableCell>
                  <TableCell>
                    <Badge variant={INVOCATION_STATUS_VARIANTS[invocation.status] ?? "secondary"}>
                      {invocation.status.replaceAll("_", " ")}
                    </Badge>
                    {invocation.error_code && (
                      <p className="mt-1 font-mono text-xs text-destructive">
                        {invocation.error_code}
                      </p>
                    )}
                    {invocation.truncated && (
                      <p className="mt-1 text-xs text-warning">Output truncated</p>
                    )}
                  </TableCell>
                  <TableCell className="text-xs">
                    <span className="capitalize">
                      {invocation.principal_type.replace("_", " ")}
                    </span>
                    {invocation.acting_service && (
                      <span className="text-muted-foreground">
                        {" "}
                        via {invocation.acting_service}
                      </span>
                    )}
                    <p className="font-mono text-[11px] text-muted-foreground">
                      {shortId(invocation.principal_id)}
                    </p>
                  </TableCell>
                  <TableCell className="space-y-0.5 text-xs">
                    {invocation.execution_id && (
                      <Link
                        className="block underline-offset-2 hover:underline"
                        to={orgPath(`w/${workspace.slug}/executions/${invocation.execution_id}`)}
                      >
                        Execution {shortId(invocation.execution_id)}
                      </Link>
                    )}
                    {invocation.approval_id && (
                      <Link
                        className="block underline-offset-2 hover:underline"
                        to={orgPath(`approvals/${invocation.approval_id}`)}
                      >
                        Approval {shortId(invocation.approval_id)}
                      </Link>
                    )}
                    {!invocation.execution_id && !invocation.approval_id && (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right text-xs tabular-nums">
                    {invocation.duration_ms} ms
                  </TableCell>
                  <TableCell
                    className="whitespace-nowrap text-muted-foreground"
                    title={formatDateTime(invocation.created_at)}
                  >
                    {formatRelative(invocation.created_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pager
            offset={offset}
            pageSize={PAGE_SIZE}
            count={invocations.data.count}
            busy={invocations.isFetching}
            onOffsetChange={setOffset}
          />
        </>
      )}
    </Card>
  );
}
