import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { InboxIcon } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { Pager } from "@/components/common/pager";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Card } from "@/components/ui/card";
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
import { APPROVAL_STATUS_LABELS, DECIDED_STATUSES } from "@/features/approvals/labels";
import { ActorLabel, ApprovalStatusBadge } from "@/features/approvals/parts";
import { RiskBadge } from "@/features/integrations/parts";
import { useOrg } from "@/features/organizations/org-context";
import {
  type ApprovalFilters,
  type ApprovalRequest,
  type ApprovalStatus,
  approvalKeys,
  approvalsApi,
} from "@/lib/api/approvals";
import { cn, formatDateTime, formatRelative, shortId } from "@/lib/utils";

const PAGE_SIZE = 25;
type Tab = "pending" | "decided" | "all";

const TABS: { value: Tab; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "decided", label: "Decided" },
  { value: "all", label: "All" },
];

function ApprovalsTable({
  approvals,
  showStatus,
}: {
  approvals: ApprovalRequest[];
  showStatus: boolean;
}) {
  const { orgPath, workspaces } = useOrg();
  const workspaceOf = (id: string) => workspaces.find((workspace) => workspace.id === id);
  return (
    <Table aria-label="Approval requests">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Action</TableHead>
          <TableHead>Risk</TableHead>
          <TableHead>Requested by</TableHead>
          <TableHead>Agent</TableHead>
          {showStatus && <TableHead>Status</TableHead>}
          <TableHead>Created</TableHead>
          <TableHead>Expires</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {approvals.map((approval) => {
          const workspace = workspaceOf(approval.workspace_id);
          return (
            <TableRow key={approval.id}>
              <TableCell className="max-w-80">
                <Link
                  to={orgPath(`approvals/${approval.id}`)}
                  className="font-mono text-sm font-medium hover:underline focus-visible:underline"
                >
                  {approval.tool}
                </Link>
                <p className="truncate text-xs text-muted-foreground">
                  {workspace ? `${workspace.name} · ` : ""}
                  {approval.target_resource}
                </p>
              </TableCell>
              <TableCell>
                <RiskBadge value={approval.risk_category} />
              </TableCell>
              <TableCell className="max-w-48 text-sm">
                <ActorLabel actor={approval.requested_by} />
              </TableCell>
              <TableCell className="text-xs">
                {approval.agent_key ? (
                  <span className="font-mono">{approval.agent_key}</span>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
                {approval.execution_id && workspace && (
                  <Link
                    to={orgPath(`w/${workspace.slug}/executions/${approval.execution_id}`)}
                    className="block text-muted-foreground underline-offset-2 hover:underline"
                  >
                    Execution {shortId(approval.execution_id)}
                  </Link>
                )}
              </TableCell>
              {showStatus && (
                <TableCell>
                  <ApprovalStatusBadge status={approval.status} />
                </TableCell>
              )}
              <TableCell
                className="whitespace-nowrap text-muted-foreground"
                title={formatDateTime(approval.created_at)}
              >
                {formatRelative(approval.created_at)}
              </TableCell>
              <TableCell
                className="whitespace-nowrap text-muted-foreground"
                title={formatDateTime(approval.expires_at)}
              >
                {approval.status === "pending" ? formatRelative(approval.expires_at) : "—"}
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

/** The organization's approval queue: requests in workspaces where the caller holds approval:read. */
export function ApprovalsPage() {
  const { organization } = useOrg();
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab");
  const tab: Tab = tabParam === "decided" || tabParam === "all" ? tabParam : "pending";
  const decidedParam = params.get("status") as ApprovalStatus | null;
  const decidedStatus: ApprovalStatus =
    decidedParam && DECIDED_STATUSES.includes(decidedParam) ? decidedParam : "approved";
  const [page, setPage] = useState({ key: "", offset: 0 });
  const filterKey = `${tab}:${decidedStatus}`;
  const offset = page.key === filterKey ? page.offset : 0;
  const filters: ApprovalFilters = {
    status: tab === "pending" ? "pending" : tab === "decided" ? decidedStatus : undefined,
    limit: PAGE_SIZE,
    offset,
  };
  const approvals = useQuery({
    queryKey: approvalKeys.list(organization.id, filters),
    queryFn: () => approvalsApi.list(organization.id, filters),
    placeholderData: keepPreviousData,
    refetchInterval: tab === "pending" ? 15_000 : false,
  });

  const emptyTitle =
    tab === "pending"
      ? "Nothing waits for a decision"
      : tab === "decided"
        ? `No ${APPROVAL_STATUS_LABELS[decidedStatus].toLowerCase()} requests`
        : "No approval requests yet";

  return (
    <>
      <PageHeader
        title="Approvals"
        description="Sensitive tool calls wait here for a person to approve their exact arguments. Each approval allows one call."
      />
      <div className="flex flex-wrap items-center gap-3">
        <div
          role="tablist"
          aria-label="Approval queues"
          className="inline-flex rounded-md border p-0.5"
        >
          {TABS.map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              id={`approvals-tab-${item.value}`}
              aria-selected={tab === item.value}
              aria-controls="approvals-panel"
              onClick={() =>
                setParams(item.value === "pending" ? {} : { tab: item.value }, { replace: true })
              }
              className={cn(
                "rounded-[5px] px-3 py-1 text-sm transition-colors",
                tab === item.value
                  ? "bg-secondary font-medium text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
        {tab === "decided" && (
          <Select
            value={decidedStatus}
            onValueChange={(value) =>
              setParams({ tab: "decided", status: value }, { replace: true })
            }
          >
            <SelectTrigger aria-label="Decision" className="w-48">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {DECIDED_STATUSES.map((status) => (
                <SelectItem key={status} value={status}>
                  {APPROVAL_STATUS_LABELS[status]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>
      <Card
        className="overflow-hidden"
        role="tabpanel"
        id="approvals-panel"
        aria-labelledby={`approvals-tab-${tab}`}
      >
        {approvals.isPending ? (
          <TableSkeleton rows={5} columns={6} />
        ) : approvals.isError ? (
          <ErrorState
            error={approvals.error}
            onRetry={() => void approvals.refetch()}
            className="m-4"
          />
        ) : approvals.data.results.length === 0 ? (
          <EmptyState
            icon={InboxIcon}
            title={emptyTitle}
            description="Requests appear for the workspaces where you hold approval:read."
            className="m-4 border-0"
          />
        ) : (
          <>
            <ApprovalsTable approvals={approvals.data.results} showStatus={tab !== "pending"} />
            <Pager
              offset={offset}
              pageSize={PAGE_SIZE}
              count={approvals.data.count}
              busy={approvals.isFetching}
              onOffsetChange={(next) => setPage({ key: filterKey, offset: next })}
            />
          </>
        )}
      </Card>
    </>
  );
}
