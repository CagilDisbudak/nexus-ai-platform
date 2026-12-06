import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BrainIcon,
  CheckIcon,
  DownloadIcon,
  PlusIcon,
  SearchIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { Pager } from "@/components/common/pager";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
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
import { Textarea } from "@/components/ui/textarea";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import {
  MEMORY_KINDS,
  MEMORY_KIND_LABELS,
  MEMORY_STATUS_LABELS,
  MEMORY_STATUS_VARIANTS,
} from "@/features/agents/labels";
import { useOrg } from "@/features/organizations/org-context";
import {
  type Memory,
  type MemoryKind,
  type MemoryScope,
  type MemoryStatus,
  agentKeys,
  agentsApi,
} from "@/lib/api/agents";
import { isApiError } from "@/lib/api/errors";
import type { Workspace } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatDate, formatDateTime, formatRelative } from "@/lib/utils";

const ALL = "all";
const PAGE_SIZE = 25;

function MemorySource({ memory, workspace }: { memory: Memory; workspace: Workspace }) {
  const { orgPath } = useOrg();
  if (memory.source === "agent" && memory.source_execution_id)
    return (
      <Link
        to={orgPath(`w/${workspace.slug}/executions/${memory.source_execution_id}`)}
        className="hover:underline"
      >
        Proposed by an agent
      </Link>
    );
  return <span>{memory.source === "user" ? "Added by a person" : memory.source}</span>;
}

/** Agent proposals wait here until a person approves (or rejects) them; only approved ones are used. */
export function MemoryReviewQueue({ workspace }: { workspace: Workspace }) {
  const queryClient = useQueryClient();
  const filters = { status: "pending" as const, limit: 50 };
  const pending = useQuery({
    queryKey: agentKeys.memories(workspace.id, filters),
    queryFn: () => agentsApi.memories(workspace.id, filters),
  });
  const review = useMutation({
    mutationFn: ({ memory, decision }: { memory: Memory; decision: "approve" | "reject" }) =>
      agentsApi.reviewMemory(memory.id, decision),
    onSuccess: async (memory) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.memoriesRoot(workspace.id) });
      toastSuccess(memory.status === "approved" ? "Memory approved" : "Memory rejected");
    },
    onError: (error) => toastError(error),
  });

  if (pending.isPending) return <TableSkeleton rows={2} columns={3} />;
  if (pending.isError)
    return <ErrorState error={pending.error} onRetry={() => void pending.refetch()} />;
  if (pending.data.results.length === 0)
    return (
      <p className="rounded-md border border-dashed px-4 py-5 text-center text-sm text-muted-foreground">
        Nothing to review. Agent proposals appear here before they can be used.
      </p>
    );
  return (
    <ul aria-label="Memories awaiting review" className="divide-y rounded-md border">
      {pending.data.results.map((memory) => (
        <li key={memory.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start">
          <div className="min-w-0 flex-1 space-y-1">
            <p className="text-sm whitespace-pre-wrap">{memory.content}</p>
            <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="outline">{MEMORY_KIND_LABELS[memory.kind]}</Badge>
              <MemorySource memory={memory} workspace={workspace} />
              <span title={formatDateTime(memory.created_at)}>
                {formatRelative(memory.created_at)}
              </span>
            </p>
          </div>
          <div className="flex shrink-0 gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={review.isPending}
              onClick={() => review.mutate({ memory, decision: "reject" })}
              aria-label={`Reject: ${memory.content}`}
            >
              <XIcon /> Reject
            </Button>
            <Button
              size="sm"
              disabled={review.isPending}
              onClick={() => review.mutate({ memory, decision: "approve" })}
              aria-label={`Approve: ${memory.content}`}
            >
              <CheckIcon /> Approve
            </Button>
          </div>
        </li>
      ))}
    </ul>
  );
}

function AddMemoryDialog({
  open,
  onOpenChange,
  workspace,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspace: Workspace;
}) {
  const queryClient = useQueryClient();
  const [content, setContent] = useState("");
  const [kind, setKind] = useState<MemoryKind>("knowledge");
  const [scope, setScope] = useState<MemoryScope>("workspace");
  const [expires, setExpires] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setContent("");
      setKind("knowledge");
      setScope("workspace");
      setExpires("");
      setErrors({});
    }
  }
  const create = useMutation({
    mutationFn: () =>
      agentsApi.createMemory({
        workspace_id: workspace.id,
        content: content.trim(),
        kind,
        scope,
        expires_at: expires ? new Date(`${expires}T23:59:59`).toISOString() : null,
      }),
    onSuccess: async (memory) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.memoriesRoot(workspace.id) });
      toastSuccess("Memory saved", memory.content.slice(0, 80));
      onOpenChange(false);
    },
    onError: (error) => {
      if (isApiError(error) && error.status === 400) {
        const fields = error.fieldErrors;
        setErrors(Object.keys(fields).length > 0 ? fields : { content: [error.detail] });
      } else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (!content.trim()) next.content = ["Write the memory."];
    else if (content.length > 4000) next.content = ["Use at most 4,000 characters."];
    if (expires && new Date(`${expires}T23:59:59`) <= new Date())
      next.expires_at = ["Choose a future date."];
    setErrors(next);
    if (Object.keys(next).length === 0) create.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add memory</DialogTitle>
          <DialogDescription>
            Memories you add are approved immediately. Workspace memories must not contain personal
            data.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <FormField label="Memory" errors={errors.content}>
            {(props) => (
              <Textarea
                {...props}
                rows={4}
                maxLength={4000}
                value={content}
                onChange={(event) => setContent(event.target.value)}
              />
            )}
          </FormField>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField
              label="Kind"
              errors={errors.kind}
              hint={MEMORY_KINDS.find((item) => item.value === kind)?.description}
            >
              {(props) => (
                <Select value={kind} onValueChange={(value) => setKind(value as MemoryKind)}>
                  <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {MEMORY_KINDS.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </FormField>
            <FormField
              label="Visible to"
              errors={errors.scope}
              hint={
                scope === "user" ? "Only you and agents you run." : "Everyone in the workspace."
              }
            >
              {(props) => (
                <Select value={scope} onValueChange={(value) => setScope(value as MemoryScope)}>
                  <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="workspace">Workspace</SelectItem>
                    <SelectItem value="user">Only me</SelectItem>
                  </SelectContent>
                </Select>
              )}
            </FormField>
          </div>
          <FormField
            label="Expires (optional)"
            errors={errors.expires_at}
            hint="Expired memories are no longer used and are removed automatically."
          >
            {(props) => (
              <Input
                {...props}
                type="date"
                value={expires}
                onChange={(event) => setExpires(event.target.value)}
              />
            )}
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              <BrainIcon /> {create.isPending ? "Saving…" : "Save memory"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function downloadJson(filename: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function MemoryList({ workspace, permissions }: AgentsContext) {
  const queryClient = useQueryClient();
  const canManage = permissions.has("memory:manage");
  const [status, setStatus] = useState<MemoryStatus | typeof ALL>(ALL);
  const [kind, setKind] = useState<MemoryKind | typeof ALL>(ALL);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<Memory | null>(null);
  const filters = {
    status: status === ALL ? undefined : status,
    kind: kind === ALL ? undefined : kind,
    q: search.trim() || undefined,
    limit: PAGE_SIZE,
    offset,
  };
  const memories = useQuery({
    queryKey: agentKeys.memories(workspace.id, filters),
    queryFn: () => agentsApi.memories(workspace.id, filters),
    placeholderData: keepPreviousData,
  });
  const exporter = useMutation({
    mutationFn: () => agentsApi.exportMemory(workspace.id),
    onSuccess: (data) => {
      downloadJson(`memory-${workspace.slug}.json`, data);
      toastSuccess("Memory exported", `${data.memories.length} memories`);
    },
    onError: (error) => toastError(error),
  });
  const remove = useMutation({
    mutationFn: (memory: Memory) => agentsApi.deleteMemory(memory.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.memoriesRoot(workspace.id) });
      toastSuccess("Memory deleted");
    },
    onError: (error) => toastError(error),
  });
  const count = memories.data?.count ?? 0;
  const filtered = status !== ALL || kind !== ALL || search.trim() !== "";

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Memory"
        description="Long-term memory agents can recall. Agents only propose memories; a person approves each one before it is used."
        actions={
          <>
            <Button
              variant="outline"
              onClick={() => exporter.mutate()}
              disabled={exporter.isPending}
            >
              <DownloadIcon /> {exporter.isPending ? "Exporting…" : "Export"}
            </Button>
            {canManage && (
              <Button onClick={() => setAdding(true)}>
                <PlusIcon /> Add memory
              </Button>
            )}
          </>
        }
      />
      {canManage && (
        <section aria-labelledby="memory-review-title" className="space-y-2">
          <h2 id="memory-review-title" className="text-sm font-medium">
            Awaiting review
          </h2>
          <MemoryReviewQueue workspace={workspace} />
        </section>
      )}
      <Card className="overflow-hidden">
        <CardHeader className="flex-col gap-3 sm:flex-row sm:items-end">
          <div className="space-y-1">
            <CardTitle>Memories</CardTitle>
            <CardDescription>Workspace memories and your own private ones.</CardDescription>
          </div>
          <div className="flex flex-wrap gap-2 sm:ml-auto">
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                aria-label="Search memories"
                placeholder="Search"
                className="w-52 pl-8"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setOffset(0);
                }}
              />
            </div>
            <Select
              value={status}
              onValueChange={(value) => {
                setStatus(value as typeof status);
                setOffset(0);
              }}
            >
              <SelectTrigger className="w-40" aria-label="Filter by status">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>All statuses</SelectItem>
                {(Object.keys(MEMORY_STATUS_LABELS) as MemoryStatus[]).map((value) => (
                  <SelectItem key={value} value={value}>
                    {MEMORY_STATUS_LABELS[value]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select
              value={kind}
              onValueChange={(value) => {
                setKind(value as typeof kind);
                setOffset(0);
              }}
            >
              <SelectTrigger className="w-36" aria-label="Filter by kind">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>All kinds</SelectItem>
                {MEMORY_KINDS.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {memories.isPending ? (
            <TableSkeleton rows={4} columns={5} />
          ) : memories.isError ? (
            <ErrorState
              error={memories.error}
              onRetry={() => void memories.refetch()}
              className="m-4"
            />
          ) : memories.data.results.length === 0 ? (
            <EmptyState
              icon={BrainIcon}
              title={filtered ? "No memories match" : "No memories yet"}
              description="Memories come from people adding them here and from approved agent proposals."
              className="m-4 border-0"
            />
          ) : (
            <>
              <div className={cn(memories.isPlaceholderData && "opacity-60 transition-opacity")}>
                <Table>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Memory</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead>Source</TableHead>
                      <TableHead>Expires</TableHead>
                      {canManage && <TableHead className="w-12" />}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {memories.data.results.map((memory) => (
                      <TableRow key={memory.id}>
                        <TableCell className="max-w-[28rem]">
                          <p className="whitespace-pre-wrap">{memory.content}</p>
                          <p className="mt-1 flex gap-1.5">
                            <Badge variant="outline">{MEMORY_KIND_LABELS[memory.kind]}</Badge>
                            {memory.scope === "user" && <Badge variant="secondary">Only me</Badge>}
                          </p>
                        </TableCell>
                        <TableCell>
                          <Badge variant={MEMORY_STATUS_VARIANTS[memory.status]}>
                            {MEMORY_STATUS_LABELS[memory.status]}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-sm text-muted-foreground">
                          <MemorySource memory={memory} workspace={workspace} />
                          <span className="block text-xs" title={formatDateTime(memory.created_at)}>
                            {formatRelative(memory.created_at)}
                          </span>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-muted-foreground">
                          {memory.expires_at ? formatDate(memory.expires_at) : "Never"}
                        </TableCell>
                        {canManage && (
                          <TableCell>
                            <Button
                              variant="ghost"
                              size="icon"
                              aria-label={`Delete memory: ${memory.content}`}
                              onClick={() => setDeleting(memory)}
                            >
                              <Trash2Icon className="text-destructive" />
                            </Button>
                          </TableCell>
                        )}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <Pager
                offset={offset}
                pageSize={PAGE_SIZE}
                count={count}
                busy={memories.isFetching}
                onOffsetChange={setOffset}
              />
            </>
          )}
        </CardContent>
      </Card>
      <AddMemoryDialog open={adding} onOpenChange={setAdding} workspace={workspace} />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="Delete this memory?"
        description="Agents stop recalling it immediately. This cannot be undone."
        confirmLabel="Delete memory"
        destructive
        onConfirm={() => (deleting ? remove.mutateAsync(deleting) : Promise.resolve())}
      />
    </>
  );
}

export function MemoryPage() {
  return (
    <AgentsWorkspaceGate
      suffix="memory"
      title="Memory"
      permission="memory:read"
      deniedDescription="Viewing memory requires memory:read in this workspace."
    >
      {(context) => <MemoryList key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
