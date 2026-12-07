import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { InboxIcon, PlusIcon, RotateCcwIcon, WorkflowIcon, XIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { TabList } from "@/components/common/tab-list";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useOrg } from "@/features/organizations/org-context";
import { type WorkflowContext, WorkflowGate } from "@/features/workflows/workflow-gate";
import { emptyGraph } from "@/features/workflows/graph";
import { ApiError } from "@/lib/api/errors";
import { type DeadLetter, workflowKeys, workflowsApi } from "@/lib/api/workflows";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatRelative } from "@/lib/utils";

export function WorkflowsPage() {
  return (
    <WorkflowGate suffix="workflows" title="Workflows">
      {(context) => <Workflows {...context} />}
    </WorkflowGate>
  );
}

type Tab = "workflows" | "dead-letters";

function Workflows({ workspace, permissions }: WorkflowContext) {
  const canManage = permissions.has("workflow:manage");
  const [tab, setTab] = useState<Tab>("workflows");
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Workflows"
        description="Visual workflows compiled to BPMN and run on Flowable. Every node runs with the permissions of the person who starts the run."
        actions={
          canManage && (
            <Button onClick={() => setCreating(true)}>
              <PlusIcon /> New workflow
            </Button>
          )
        }
      />
      {canManage && (
        <TabList<Tab>
          label="Workflow sections"
          idPrefix="workflows"
          className="mt-4"
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "workflows", label: "Workflows", icon: WorkflowIcon },
            { value: "dead-letters", label: "Dead letters", icon: InboxIcon },
          ]}
        />
      )}
      <div className="mt-4">
        {tab === "workflows" ? (
          <WorkflowList workspaceId={workspace.id} workspaceSlug={workspace.slug} />
        ) : (
          <DeadLetters workspaceId={workspace.id} />
        )}
      </div>
      <CreateDialog
        open={creating}
        onOpenChange={setCreating}
        workspaceId={workspace.id}
        workspaceSlug={workspace.slug}
      />
    </>
  );
}

function WorkflowList({
  workspaceId,
  workspaceSlug,
}: {
  workspaceId: string;
  workspaceSlug: string;
}) {
  const { orgPath } = useOrg();
  const list = useQuery({
    queryKey: workflowKeys.list(workspaceId),
    queryFn: () => workflowsApi.list(workspaceId),
  });
  if (list.isPending) return <TableSkeleton rows={4} columns={4} />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0)
    return (
      <EmptyState
        icon={WorkflowIcon}
        title="No workflows yet"
        description="Start from a template (document approval, support escalation, security review, SDLC) or a blank canvas."
      />
    );
  return (
    <div className="rounded-xl border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>State</TableHead>
            <TableHead>Published</TableHead>
            <TableHead>Updated</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {list.data.map((workflow) => (
            <TableRow key={workflow.id}>
              <TableCell>
                <Link
                  className="font-medium hover:underline"
                  to={orgPath(`w/${workspaceSlug}/workflows/${workflow.id}`)}
                >
                  {workflow.name}
                </Link>
                {workflow.description && (
                  <p className="max-w-md truncate text-xs text-muted-foreground">
                    {workflow.description}
                  </p>
                )}
              </TableCell>
              <TableCell>
                {workflow.valid ? (
                  <Badge variant="success">Valid</Badge>
                ) : (
                  <Badge variant="warning">
                    {workflow.problems.length} problem{workflow.problems.length === 1 ? "" : "s"}
                  </Badge>
                )}
              </TableCell>
              <TableCell>
                {workflow.latest_version > 0 ? (
                  <Badge variant="info">v{workflow.latest_version}</Badge>
                ) : (
                  <span className="text-sm text-muted-foreground">Draft</span>
                )}
              </TableCell>
              <TableCell className="text-sm text-muted-foreground">
                {formatRelative(workflow.updated_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function CreateDialog({
  open,
  onOpenChange,
  workspaceId,
  workspaceSlug,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  workspaceSlug: string;
}) {
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("");
  const catalog = useQuery({
    queryKey: workflowKeys.catalog(workspaceId),
    queryFn: () => workflowsApi.catalog(workspaceId),
    enabled: open,
  });
  const create = useMutation({
    mutationFn: () =>
      workflowsApi.create(
        workspaceId,
        template ? { name, template } : { name, graph: emptyGraph() },
      ),
    onSuccess: (workflow) => {
      void queryClient.invalidateQueries({ queryKey: workflowKeys.list(workspaceId) });
      onOpenChange(false);
      setName("");
      setTemplate("");
      void navigate(orgPath(`w/${workspaceSlug}/workflows/${workflow.id}`));
    },
    onError: (error) => toastError(error),
  });
  const nameErrors =
    create.error instanceof ApiError
      ? create.error.errors.filter((e) => e.field === "name").map((e) => e.message)
      : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>New workflow</DialogTitle>
            <DialogDescription>
              Templates fill in a working graph; set their placeholders (agents, repositories,
              servers) before publishing.
            </DialogDescription>
          </DialogHeader>
          <FormField label="Name" errors={nameErrors}>
            {(props) => (
              <Input
                {...props}
                value={name}
                onChange={(event) => setName(event.target.value)}
                required
                maxLength={120}
              />
            )}
          </FormField>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Start from</legend>
            {[
              { key: "", name: "Blank canvas", description: "Start → End." },
              ...(catalog.data?.templates ?? []),
            ].map((item) => (
              <label
                key={item.key || "blank"}
                className="flex cursor-pointer items-start gap-2 rounded-md border p-2 text-sm has-checked:border-primary"
              >
                <input
                  type="radio"
                  name="template"
                  value={item.key}
                  checked={template === item.key}
                  onChange={() => setTemplate(item.key)}
                  className="mt-1"
                />
                <span>
                  <span className="font-medium">{item.name}</span>
                  <span className="block text-xs text-muted-foreground">{item.description}</span>
                </span>
              </label>
            ))}
            {catalog.isError && <ErrorState error={catalog.error} />}
          </fieldset>
          <DialogFooter>
            <Button type="submit" disabled={create.isPending || !name.trim()}>
              Create
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DeadLetters({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const letters = useQuery({
    queryKey: workflowKeys.deadLetters(workspaceId),
    queryFn: () => workflowsApi.deadLetters(workspaceId),
  });
  const replay = useMutation({
    mutationFn: (letter: DeadLetter) => workflowsApi.replay(letter.id),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: workflowKeys.deadLetters(workspaceId) });
      if (result.outcome === "failed")
        toastError(new Error("The replay failed again; the letter stays open."));
      else
        toastSuccess(
          result.outcome === "replayed" ? "Event replayed" : "Already processed — letter discarded",
        );
    },
    onError: (error) => toastError(error),
  });
  const discard = useMutation({
    mutationFn: (letter: DeadLetter) => workflowsApi.discard(letter.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: workflowKeys.deadLetters(workspaceId) });
      toastSuccess("Dead letter discarded");
    },
    onError: (error) => toastError(error),
  });
  if (letters.isPending) return <TableSkeleton rows={3} columns={4} />;
  if (letters.isError)
    return <ErrorState error={letters.error} onRetry={() => void letters.refetch()} />;
  if (letters.data.length === 0)
    return (
      <EmptyState
        icon={InboxIcon}
        title="No dead letters"
        description="Events that keep failing after their retries appear here for inspection and replay."
      />
    );
  return (
    <div className="rounded-xl border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Event</TableHead>
            <TableHead>Reason</TableHead>
            <TableHead>Attempts</TableHead>
            <TableHead>Status</TableHead>
            <TableHead className="text-right">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {letters.data.map((letter) => (
            <TableRow key={letter.id}>
              <TableCell>
                <div className="font-mono text-xs">{letter.topic}</div>
                <div className="text-xs text-muted-foreground">
                  {formatRelative(letter.created_at)}
                </div>
              </TableCell>
              <TableCell className="max-w-sm truncate text-sm" title={letter.reason}>
                {letter.reason}
              </TableCell>
              <TableCell className="tabular-nums">{letter.history.length}</TableCell>
              <TableCell>
                <Badge
                  variant={
                    letter.status === "open"
                      ? "warning"
                      : letter.status === "replayed"
                        ? "success"
                        : "secondary"
                  }
                >
                  {letter.status}
                </Badge>
              </TableCell>
              <TableCell className="text-right">
                {letter.status === "open" && (
                  <div className="flex justify-end gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={replay.isPending}
                      onClick={() => replay.mutate(letter)}
                    >
                      <RotateCcwIcon /> Replay
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={discard.isPending}
                      onClick={() => discard.mutate(letter)}
                    >
                      <XIcon /> Discard
                    </Button>
                  </div>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
