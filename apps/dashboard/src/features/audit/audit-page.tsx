import { useInfiniteQuery } from "@tanstack/react-query";
import { FilterIcon, LockIcon, ScrollTextIcon } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";

import { OutcomeBadge } from "@/components/common/badges";
import { CopyButton } from "@/components/common/copy-button";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useOrg } from "@/features/organizations/org-context";
import { type AuditFilters, api, queryKeys } from "@/lib/api/endpoints";
import type { AuditEvent } from "@/lib/api/types";
import { formatDateTime, formatRelative, shortId } from "@/lib/utils";

const ALL = "all";

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-3 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

function AuditEventSheet({ event, onClose }: { event: AuditEvent | null; onClose: () => void }) {
  return (
    <Sheet open={event !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent>
        {event && (
          <>
            <SheetHeader>
              <SheetTitle className="font-mono text-sm">{event.action}</SheetTitle>
              <SheetDescription>{formatDateTime(event.occurred_at)}</SheetDescription>
            </SheetHeader>
            <dl className="divide-y px-6">
              <DetailRow label="Outcome">
                <OutcomeBadge value={event.outcome} />
              </DetailRow>
              <DetailRow label="Actor">
                {event.actor.label || "—"}{" "}
                <span className="text-muted-foreground">({event.actor.type})</span>
              </DetailRow>
              <DetailRow label="Resource">
                {event.resource.type ? (
                  <>
                    {event.resource.type} <Mono>{event.resource.id}</Mono>
                  </>
                ) : (
                  "—"
                )}
              </DetailRow>
              <DetailRow label="Correlation ID">
                <div className="flex items-center gap-2">
                  <Mono className="break-all">{event.correlation_id}</Mono>
                  <CopyButton value={event.correlation_id} label="Copy" />
                </div>
              </DetailRow>
              <DetailRow label="Workspace">
                {event.workspace_id ? <Mono>{event.workspace_id}</Mono> : "—"}
              </DetailRow>
              <DetailRow label="Client">
                {event.ip_address ?? "—"}
                {event.user_agent && (
                  <p className="text-xs text-muted-foreground">{event.user_agent}</p>
                )}
              </DetailRow>
              <DetailRow label="Event ID">
                <Mono>{event.id}</Mono>
              </DetailRow>
            </dl>
            <div className="px-6 pb-6">
              <p className="mb-2 text-xs font-medium text-muted-foreground">Metadata (sanitized)</p>
              <pre className="overflow-x-auto rounded-lg border bg-muted/40 p-3 font-mono text-[12px] leading-relaxed">
                {JSON.stringify(event.metadata, null, 2)}
              </pre>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

export function AuditPage() {
  const { organization, can } = useOrg();
  const [actionInput, setActionInput] = useState("");
  const [filters, setFilters] = useState<AuditFilters>({});
  const [selected, setSelected] = useState<AuditEvent | null>(null);
  const allowed = can("audit:read");

  const events = useInfiniteQuery({
    queryKey: queryKeys.audit(organization.id, filters),
    queryFn: ({ pageParam }) =>
      pageParam
        ? api.auditPage(pageParam)
        : api.auditEvents(organization.id, { ...filters, limit: 50 }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next,
    enabled: allowed,
  });

  function applyAction(event: FormEvent) {
    event.preventDefault();
    setFilters((current) => ({ ...current, action: actionInput.trim() || undefined }));
  }

  if (!allowed) {
    return (
      <>
        <PageHeader
          title="Audit log"
          description="Append-only record of security-relevant activity."
        />
        <EmptyState
          icon={LockIcon}
          title="You don't have access to the audit log"
          description="Reading audit events requires the audit:read permission (Organization Administrator, Security Reviewer, or Auditor)."
        />
      </>
    );
  }

  const rows = events.data?.pages.flatMap((page) => page.results) ?? [];

  return (
    <>
      <PageHeader
        title="Audit log"
        description="Append-only record of authentication, access, and configuration changes. Events cannot be modified or deleted through the application."
      />
      <form onSubmit={applyAction} className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <label htmlFor="audit-action" className="text-xs text-muted-foreground">
            Action (exact, or prefix ending in .*)
          </label>
          <Input
            id="audit-action"
            className="w-64 font-mono"
            placeholder="workspace.*"
            value={actionInput}
            onChange={(event) => setActionInput(event.target.value)}
          />
        </div>
        <div className="grid gap-1">
          <span className="text-xs text-muted-foreground">Outcome</span>
          <Select
            value={filters.outcome ?? ALL}
            onValueChange={(value) =>
              setFilters((current) => ({ ...current, outcome: value === ALL ? undefined : value }))
            }
          >
            <SelectTrigger className="w-40" aria-label="Outcome filter">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All outcomes</SelectItem>
              <SelectItem value="success">Success</SelectItem>
              <SelectItem value="failure">Failure</SelectItem>
              <SelectItem value="denied">Denied</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <Button type="submit" variant="outline">
          <FilterIcon /> Apply
        </Button>
        {(filters.action ?? filters.outcome) && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              setActionInput("");
              setFilters({});
            }}
          >
            Clear
          </Button>
        )}
      </form>
      <Card className="overflow-hidden">
        {events.isPending ? (
          <TableSkeleton rows={8} columns={5} />
        ) : events.isError ? (
          <ErrorState error={events.error} onRetry={() => void events.refetch()} className="m-4" />
        ) : rows.length === 0 ? (
          <EmptyState
            icon={ScrollTextIcon}
            title="No events match these filters"
            className="m-4 border-0"
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Time</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Actor</TableHead>
                <TableHead>Resource</TableHead>
                <TableHead>Outcome</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((event) => (
                <TableRow
                  key={event.id}
                  className="cursor-pointer"
                  tabIndex={0}
                  onClick={() => setSelected(event)}
                  onKeyDown={(keyEvent) => {
                    if (keyEvent.key === "Enter" || keyEvent.key === " ") {
                      keyEvent.preventDefault();
                      setSelected(event);
                    }
                  }}
                >
                  <TableCell
                    className="whitespace-nowrap text-muted-foreground"
                    title={formatDateTime(event.occurred_at)}
                  >
                    {formatRelative(event.occurred_at)}
                  </TableCell>
                  <TableCell className="font-mono text-[12.5px]">{event.action}</TableCell>
                  <TableCell className="max-w-56 truncate">
                    {event.actor.label || event.actor.type}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {event.resource.type ? (
                      <>
                        {event.resource.type} <Mono>{shortId(event.resource.id)}</Mono>
                      </>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell>
                    <OutcomeBadge value={event.outcome} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {events.hasNextPage && (
          <div className="flex justify-center border-t p-3">
            <Button
              variant="outline"
              size="sm"
              onClick={() => void events.fetchNextPage()}
              disabled={events.isFetchingNextPage}
            >
              {events.isFetchingNextPage ? "Loading…" : "Load more"}
            </Button>
          </div>
        )}
      </Card>
      <AuditEventSheet event={selected} onClose={() => setSelected(null)} />
    </>
  );
}
