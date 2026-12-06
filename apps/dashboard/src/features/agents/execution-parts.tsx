import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { STATUS_LABELS, STATUS_VARIANTS, formatUsd, isFailureCode } from "@/features/agents/labels";
import type { ExecutionStatus, ExecutionSummary } from "@/lib/api/agents";
import { formatDateTime, formatRelative } from "@/lib/utils";

export function ExecutionStatusBadge({ status }: { status: ExecutionStatus }) {
  return (
    <Badge variant={STATUS_VARIANTS[status]} data-testid="execution-status">
      {STATUS_LABELS[status]}
    </Badge>
  );
}

export function ExecutionsTable({
  executions,
  hrefFor,
  showAgent = true,
}: {
  executions: ExecutionSummary[];
  hrefFor: (execution: ExecutionSummary) => string;
  showAgent?: boolean;
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Task</TableHead>
          {showAgent && <TableHead>Agent</TableHead>}
          <TableHead>Status</TableHead>
          <TableHead className="text-right">Tokens</TableHead>
          <TableHead className="text-right">Cost</TableHead>
          <TableHead>Started</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {executions.map((execution) => (
          <TableRow key={execution.id}>
            <TableCell className="max-w-96">
              <Link
                to={hrefFor(execution)}
                className="line-clamp-2 font-medium hover:underline focus-visible:underline"
              >
                {execution.task}
              </Link>
              {isFailureCode(execution.status, execution.error_code) && (
                <p className="truncate font-mono text-xs text-destructive">
                  {execution.error_code}
                </p>
              )}
            </TableCell>
            {showAgent && (
              <TableCell className="whitespace-nowrap">
                <span className="font-mono text-xs">{execution.agent_key}</span>
                <span className="text-xs text-muted-foreground"> v{execution.agent_version}</span>
              </TableCell>
            )}
            <TableCell>
              <ExecutionStatusBadge status={execution.status} />
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {execution.tokens_used.toLocaleString("en")}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {formatUsd(execution.cost_usd)}
            </TableCell>
            <TableCell
              className="whitespace-nowrap text-muted-foreground"
              title={formatDateTime(execution.created_at)}
            >
              {formatRelative(execution.created_at)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
