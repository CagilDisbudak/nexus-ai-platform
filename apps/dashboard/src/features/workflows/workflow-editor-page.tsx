import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  HistoryIcon,
  ListTreeIcon,
  PlayIcon,
  SaveIcon,
  ShieldCheckIcon,
  Trash2Icon,
  UploadCloudIcon,
  WorkflowIcon,
} from "lucide-react";
import { lazy, type FormEvent, Suspense, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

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
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { useOrg } from "@/features/organizations/org-context";
import { connect, createNode, edgeKindOptions, removeNode } from "@/features/workflows/graph";
import { CATEGORY_ORDER, RUN_STATUS } from "@/features/workflows/labels";
import { WorkflowCanvas } from "@/features/workflows/workflow-canvas";
import { type WorkflowContext, WorkflowGate } from "@/features/workflows/workflow-gate";
import { ApiError } from "@/lib/api/errors";
import {
  type ConfigField,
  type EdgeKind,
  type GraphEdge,
  type GraphNode,
  type NodeTypeInfo,
  type Workflow,
  type WorkflowGraph,
  workflowKeys,
  workflowsApi,
} from "@/lib/api/workflows";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative, shortId } from "@/lib/utils";

const BpmnViewer = lazy(async () => ({
  default: (await import("@/features/workflows/bpmn-viewer")).BpmnViewer,
}));

export function WorkflowEditorPage() {
  return (
    <WorkflowGate suffix="workflows" title="Workflow">
      {(context) => <EditorLoader {...context} />}
    </WorkflowGate>
  );
}

function EditorLoader(context: WorkflowContext) {
  const { workflowId = "" } = useParams();
  const { workspace } = context;
  const workflow = useQuery({
    queryKey: workflowKeys.detail(workflowId),
    queryFn: () => workflowsApi.get(workspace.id, workflowId),
  });
  const catalog = useQuery({
    queryKey: workflowKeys.catalog(workspace.id),
    queryFn: () => workflowsApi.catalog(workspace.id),
    staleTime: 5 * 60_000,
  });
  if (workflow.isPending || catalog.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-[560px]" />
      </div>
    );
  if (workflow.isError)
    return <ErrorState error={workflow.error} onRetry={() => void workflow.refetch()} />;
  if (catalog.isError)
    return <ErrorState error={catalog.error} onRetry={() => void catalog.refetch()} />;
  return (
    <Editor
      key={workflow.data.id}
      context={context}
      workflow={workflow.data}
      catalog={catalog.data.nodes}
    />
  );
}

type Tab = "editor" | "versions" | "runs";

function Editor({
  context,
  workflow,
  catalog,
}: {
  context: WorkflowContext;
  workflow: Workflow;
  catalog: NodeTypeInfo[];
}) {
  const { workspace, permissions, httpRequestsEnabled } = context;
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const canManage = permissions.has("workflow:manage");
  const canExecute = permissions.has("workflow:execute");
  const [tab, setTab] = useState<Tab>("editor");
  const [graph, setGraph] = useState<WorkflowGraph>(workflow.graph);
  const [saved, setSaved] = useState<Workflow>(workflow);
  const [dirty, setDirty] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const info = useMemo(() => new Map(catalog.map((item) => [item.type, item])), [catalog]);

  // Unsaved changes are kept when the user tries to leave the page.
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function change(next: WorkflowGraph) {
    setGraph(next);
    setDirty(true);
  }

  const save = useMutation({
    mutationFn: () =>
      workflowsApi.update(workspace.id, saved.id, { revision: saved.revision, graph }),
    onSuccess: (updated) => {
      setSaved(updated);
      setDirty(false);
      queryClient.setQueryData(workflowKeys.detail(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: workflowKeys.list(workspace.id) });
      toastSuccess(
        updated.valid ? "Saved" : "Saved with problems",
        updated.valid
          ? undefined
          : `${updated.problems.length} problem(s) must be fixed before publishing.`,
      );
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "revision_conflict")
        toastError(
          error,
          "Someone else saved this workflow. Reload to see their version; your edits are kept until then.",
        );
      else toastError(error);
    },
  });
  const publish = useMutation({
    mutationFn: () => workflowsApi.publish(workspace.id, saved.id, saved.revision),
    onSuccess: (version) => {
      setSaved({ ...saved, latest_version: version.number });
      void queryClient.invalidateQueries({ queryKey: workflowKeys.versions(saved.id) });
      void queryClient.invalidateQueries({ queryKey: workflowKeys.list(workspace.id) });
      toastSuccess(`Published version ${version.number}`, "Deployed to the workflow engine.");
    },
    onError: (error) => toastError(error),
  });

  const problems = saved.problems;
  const problemsByNode = useMemo(() => {
    const counts = new Map<string, number>();
    if (dirty) return counts;
    for (const problem of problems)
      if (problem.node) counts.set(problem.node, (counts.get(problem.node) ?? 0) + 1);
    return counts;
  }, [problems, dirty]);
  const kinds = new Map(graph.nodes.map((node) => [node.id, info.get(node.type)?.kind ?? "task"]));
  const types = new Map(graph.nodes.map((node) => [node.id, node.type]));
  const selectedNode = graph.nodes.find((node) => node.id === selected);
  const selectedEdge = graph.edges.find((edge) => edge.id === selected);

  function addNode(item: NodeTypeInfo) {
    const rightmost = Math.max(0, ...graph.nodes.map((node) => node.position?.x ?? 0));
    const node = createNode(item, graph.nodes, { x: rightmost + 220, y: 120 });
    change({ ...graph, nodes: [...graph.nodes, node] });
    setSelected(node.id);
  }

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={orgPath(`w/${workspace.slug}/workflows`)} className="hover:underline">
            Workflows · {workspace.name}
          </Link>
        }
        title={saved.name}
        description={saved.description || undefined}
        actions={
          <>
            {saved.latest_version > 0 ? (
              <Badge variant="info">Published v{saved.latest_version}</Badge>
            ) : (
              <Badge variant="secondary">Draft</Badge>
            )}
            {canManage && (
              <Button
                variant="outline"
                disabled={!dirty || save.isPending}
                onClick={() => save.mutate()}
              >
                <SaveIcon /> {dirty ? "Save" : "Saved"}
              </Button>
            )}
            {canManage && (
              <Button
                variant="outline"
                disabled={dirty || !saved.valid || publish.isPending}
                title={dirty ? "Save first" : !saved.valid ? "Fix the problems first" : undefined}
                onClick={() => publish.mutate()}
              >
                <UploadCloudIcon /> Publish
              </Button>
            )}
            {canExecute && (
              <Button disabled={saved.latest_version === 0} onClick={() => setRunning(true)}>
                <PlayIcon /> Run
              </Button>
            )}
          </>
        }
      />
      <TabList<Tab>
        label="Workflow sections"
        idPrefix="workflow"
        className="mt-4"
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "editor", label: "Editor", icon: WorkflowIcon },
          {
            value: "versions",
            label: "Versions",
            icon: HistoryIcon,
            badge: saved.latest_version || undefined,
          },
          { value: "runs", label: "Runs", icon: ListTreeIcon },
        ]}
      />
      {tab === "editor" && (
        <div className="mt-4 grid gap-4 lg:grid-cols-[160px_minmax(0,1fr)] xl:grid-cols-[150px_minmax(0,1fr)_280px]">
          {canManage ? (
            <NodeLibrary
              catalog={catalog}
              onAdd={addNode}
              httpRequestsEnabled={httpRequestsEnabled}
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              Read-only: editing requires workflow:manage.
            </p>
          )}
          <div className="space-y-3">
            <WorkflowCanvas
              graph={graph}
              catalog={catalog}
              problemsByNode={problemsByNode}
              selected={selected}
              editable={canManage}
              onSelect={setSelected}
              onMove={(id, position) =>
                change({
                  ...graph,
                  nodes: graph.nodes.map((node) => (node.id === id ? { ...node, position } : node)),
                })
              }
              onRemoveNodes={(ids) => change(ids.reduce((next, id) => removeNode(next, id), graph))}
              onRemoveEdges={(ids) =>
                change({ ...graph, edges: graph.edges.filter((edge) => !ids.includes(edge.id)) })
              }
              onConnect={(source, target) => change(connect(graph, source, target, kinds, types))}
            />
            <ProblemList
              dirty={dirty}
              problems={problems}
              requiredPermissions={saved.required_permissions}
              onSelect={setSelected}
            />
          </div>
          <aside className="space-y-3 lg:col-span-2 xl:col-span-1" aria-label="Properties">
            {selectedNode ? (
              <NodePanel
                key={selectedNode.id}
                node={selectedNode}
                info={info.get(selectedNode.type)}
                editable={canManage}
                httpRequestsEnabled={httpRequestsEnabled}
                onChange={(updated) =>
                  change({
                    ...graph,
                    nodes: graph.nodes.map((node) => (node.id === updated.id ? updated : node)),
                  })
                }
                onRemove={() => {
                  change(removeNode(graph, selectedNode.id));
                  setSelected(null);
                }}
              />
            ) : selectedEdge ? (
              <EdgePanel
                key={selectedEdge.id}
                edge={selectedEdge}
                options={edgeKindOptions(kinds.get(selectedEdge.source))}
                editable={canManage}
                onChange={(updated) =>
                  change({
                    ...graph,
                    edges: graph.edges.map((edge) => (edge.id === updated.id ? updated : edge)),
                  })
                }
                onRemove={() => {
                  change({
                    ...graph,
                    edges: graph.edges.filter((edge) => edge.id !== selectedEdge.id),
                  });
                  setSelected(null);
                }}
              />
            ) : (
              <WorkflowPanel graph={graph} editable={canManage} onChange={change} />
            )}
          </aside>
        </div>
      )}
      {tab === "versions" && <Versions workspaceId={workspace.id} workflowId={saved.id} />}
      {tab === "runs" && (
        <Runs workspaceId={workspace.id} workspaceSlug={workspace.slug} workflowId={saved.id} />
      )}
      <RunDialog
        open={running}
        onOpenChange={setRunning}
        workspaceId={workspace.id}
        workspaceSlug={workspace.slug}
        workflow={saved}
        inputs={(graph.inputs ?? []).map((input) => input.name)}
      />
    </>
  );
}

function NodeLibrary({
  catalog,
  onAdd,
  httpRequestsEnabled,
}: {
  catalog: NodeTypeInfo[];
  onAdd: (item: NodeTypeInfo) => void;
  httpRequestsEnabled: boolean;
}) {
  const groups = CATEGORY_ORDER.map((category) => ({
    category,
    items: catalog.filter((item) => item.category === category && item.type !== "start"),
  })).filter((group) => group.items.length > 0);
  return (
    <nav aria-label="Node library" className="space-y-3">
      {groups.map((group) => (
        <div key={group.category}>
          <h2 className="mb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">
            {group.category}
          </h2>
          <ul className="space-y-1">
            {group.items.map((item) => (
              <li key={item.type}>
                <button
                  type="button"
                  className="w-full rounded-md border px-2 py-1.5 text-left text-sm hover:bg-accent"
                  title={item.description}
                  onClick={() => onAdd(item)}
                >
                  {item.label}
                  {item.type === "http_request" && !httpRequestsEnabled && (
                    <span className="block text-[11px] text-warning">
                      Turned off (feature flag)
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function ProblemList({
  dirty,
  problems,
  requiredPermissions,
  onSelect,
}: {
  dirty: boolean;
  problems: Workflow["problems"];
  requiredPermissions: string[];
  onSelect: (id: string) => void;
}) {
  if (dirty)
    return <p className="text-sm text-muted-foreground">Unsaved changes — save to validate.</p>;
  return (
    <div className="space-y-2 rounded-xl border p-3 text-sm">
      {problems.length === 0 ? (
        <p className="flex items-center gap-1.5 text-success">
          <CheckCircle2Icon className="size-4" /> The workflow is valid and can be published.
        </p>
      ) : (
        <ul className="space-y-1" aria-label="Problems">
          {problems.map((problem, index) => (
            <li key={`${problem.code}-${index}`} className="flex items-start gap-1.5">
              <AlertTriangleIcon className="mt-0.5 size-4 shrink-0 text-warning" />
              {problem.node || problem.edge ? (
                <button
                  type="button"
                  className="text-left hover:underline"
                  onClick={() => onSelect((problem.node ?? problem.edge) as string)}
                >
                  {problem.message}
                </button>
              ) : (
                <span>{problem.message}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {requiredPermissions.length > 0 && (
        <p className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
          <ShieldCheckIcon className="size-3.5" /> Starting a run needs:
          {requiredPermissions.map((permission) => (
            <code key={permission} className="rounded bg-muted px-1">
              {permission}
            </code>
          ))}
        </p>
      )}
    </div>
  );
}

function stringify(value: unknown): string {
  if (value === undefined || value === null) return "";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function ConfigInput({
  field,
  value,
  disabled,
  onChange,
}: {
  field: ConfigField;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
}) {
  const id = `config-${field.name}`;
  const [text, setText] = useState(stringify(value));
  const [jsonError, setJsonError] = useState<string | null>(null);
  let control;
  if (field.kind === "select")
    control = (
      <select
        id={id}
        disabled={disabled}
        className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
        value={typeof value === "string" ? value : ""}
        onChange={(event) => onChange(event.target.value || undefined)}
      >
        <option value="">—</option>
        {field.options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  else if (field.kind === "boolean")
    control = (
      <input
        id={id}
        type="checkbox"
        disabled={disabled}
        checked={value === true}
        onChange={(event) => onChange(event.target.checked)}
      />
    );
  else if (field.kind === "number")
    control = (
      <Input
        id={id}
        type="number"
        disabled={disabled}
        value={typeof value === "number" ? value : ""}
        onChange={(event) =>
          onChange(event.target.value === "" ? undefined : Number(event.target.value))
        }
      />
    );
  else if (field.kind === "json")
    control = (
      <Textarea
        id={id}
        disabled={disabled}
        className="font-mono text-xs"
        rows={4}
        value={text}
        aria-invalid={Boolean(jsonError)}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => {
          if (!text.trim()) {
            setJsonError(null);
            onChange(undefined);
            return;
          }
          try {
            onChange(JSON.parse(text));
            setJsonError(null);
          } catch {
            setJsonError("Not valid JSON.");
          }
        }}
      />
    );
  else if (
    field.kind === "text" &&
    ["prompt", "message", "details", "question"].includes(field.name)
  )
    control = (
      <Textarea
        id={id}
        disabled={disabled}
        rows={4}
        value={typeof value === "string" ? value : ""}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  else
    control = (
      <Input
        id={id}
        disabled={disabled}
        className={field.kind === "expression" || field.kind === "id" ? "font-mono" : undefined}
        value={typeof value === "string" ? value : stringify(value)}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  return (
    <div className="grid gap-1">
      <Label htmlFor={id}>
        {field.label}
        {field.required && <span className="text-destructive"> *</span>}
      </Label>
      {control}
      {jsonError ? (
        <p className="text-xs text-destructive">{jsonError}</p>
      ) : (
        field.description && <p className="text-xs text-muted-foreground">{field.description}</p>
      )}
    </div>
  );
}

function NodePanel({
  node,
  info,
  editable,
  httpRequestsEnabled,
  onChange,
  onRemove,
}: {
  node: GraphNode;
  info: NodeTypeInfo | undefined;
  editable: boolean;
  httpRequestsEnabled: boolean;
  onChange: (node: GraphNode) => void;
  onRemove: () => void;
}) {
  const config = node.config ?? {};
  return (
    <div className="space-y-3 rounded-xl border p-3">
      <div>
        <p className="text-xs text-muted-foreground">{info?.label ?? node.type}</p>
        <p className="font-mono text-xs text-muted-foreground">id: {node.id}</p>
        {info && <p className="mt-1 text-sm">{info.description}</p>}
        {info?.external_write && (
          <p className="mt-1 text-xs text-warning">
            External write: never retried automatically; risk policy and approvals apply.
          </p>
        )}
        {node.type === "http_request" && !httpRequestsEnabled && (
          <p className="mt-1 text-xs text-warning">
            HTTP Request nodes are turned off in this workspace; runs fail at this node.
          </p>
        )}
      </div>
      <div className="grid gap-1">
        <Label htmlFor="node-label">Label</Label>
        <Input
          id="node-label"
          disabled={!editable}
          value={node.label ?? ""}
          onChange={(event) => onChange({ ...node, label: event.target.value })}
        />
      </div>
      {info?.config.map((field) => (
        <ConfigInput
          key={field.name}
          field={field}
          value={config[field.name]}
          disabled={!editable}
          onChange={(value) => {
            const next = { ...config };
            if (value === undefined || value === "") delete next[field.name];
            else next[field.name] = value;
            onChange({ ...node, config: next });
          }}
        />
      ))}
      {info && info.kind === "task" && (
        <div className="grid grid-cols-2 gap-2">
          <div className="grid gap-1">
            <Label htmlFor="node-timeout">Timeout (s)</Label>
            <Input
              id="node-timeout"
              type="number"
              min={1}
              max={info.max_timeout_seconds}
              disabled={!editable}
              value={node.timeout_seconds ?? ""}
              onChange={(event) =>
                onChange({
                  ...node,
                  timeout_seconds: event.target.value ? Number(event.target.value) : undefined,
                })
              }
            />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="node-retries">Retries</Label>
            <Input
              id="node-retries"
              type="number"
              min={0}
              max={10}
              disabled={!editable || info.external_write}
              value={info.external_write ? 0 : (node.retry?.max_attempts ?? 0)}
              onChange={(event) =>
                onChange({
                  ...node,
                  retry: { ...node.retry, max_attempts: Number(event.target.value) },
                })
              }
            />
          </div>
        </div>
      )}
      {info && info.permissions.length > 0 && (
        <p className="text-xs text-muted-foreground">Needs: {info.permissions.join(", ")}</p>
      )}
      {editable && node.type !== "start" && (
        <Button variant="ghost" size="sm" className="text-destructive" onClick={onRemove}>
          <Trash2Icon /> Remove node
        </Button>
      )}
    </div>
  );
}

function EdgePanel({
  edge,
  options,
  editable,
  onChange,
  onRemove,
}: {
  edge: GraphEdge;
  options: EdgeKind[];
  editable: boolean;
  onChange: (edge: GraphEdge) => void;
  onRemove: () => void;
}) {
  return (
    <div className="space-y-3 rounded-xl border p-3">
      <p className="text-sm">
        <span className="font-mono">{edge.source}</span> →{" "}
        <span className="font-mono">{edge.target}</span>
      </p>
      <div className="grid gap-1">
        <Label htmlFor="edge-kind">Kind</Label>
        <select
          id="edge-kind"
          disabled={!editable}
          className="h-9 rounded-md border bg-transparent px-2 text-sm"
          value={edge.kind ?? "next"}
          onChange={(event) => onChange({ ...edge, kind: event.target.value as EdgeKind })}
        >
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </div>
      {edge.kind === "case" && (
        <div className="grid gap-1">
          <Label htmlFor="edge-case">Case ID</Label>
          <Input
            id="edge-case"
            className="font-mono"
            disabled={!editable}
            value={edge.case ?? ""}
            onChange={(event) => onChange({ ...edge, case: event.target.value })}
          />
        </div>
      )}
      {editable && (
        <Button variant="ghost" size="sm" className="text-destructive" onClick={onRemove}>
          <Trash2Icon /> Remove connection
        </Button>
      )}
    </div>
  );
}

function WorkflowPanel({
  graph,
  editable,
  onChange,
}: {
  graph: WorkflowGraph;
  editable: boolean;
  onChange: (graph: WorkflowGraph) => void;
}) {
  const [text, setText] = useState((graph.inputs ?? []).map((input) => input.name).join(", "));
  return (
    <div className="space-y-3 rounded-xl border p-3 text-sm">
      <p className="text-muted-foreground">
        Select a node or connection to edit it. Connect nodes by dragging from the right handle to
        the left handle; Delete removes the selection.
      </p>
      <div className="grid gap-1">
        <Label htmlFor="workflow-inputs">Inputs</Label>
        <Input
          id="workflow-inputs"
          className="font-mono"
          disabled={!editable}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onBlur={() =>
            onChange({
              ...graph,
              inputs: text
                .split(",")
                .map((name) => name.trim())
                .filter(Boolean)
                .map((name) => ({ name })),
            })
          }
        />
        <p className="text-xs text-muted-foreground">
          Comma-separated variable names asked for when a run starts; use them as {"{{name}}"}.
        </p>
      </div>
    </div>
  );
}

function Versions({ workspaceId, workflowId }: { workspaceId: string; workflowId: string }) {
  const versions = useQuery({
    queryKey: workflowKeys.versions(workflowId),
    queryFn: () => workflowsApi.versions(workspaceId, workflowId),
  });
  const [shown, setShown] = useState<number | null>(null);
  if (versions.isPending) return <TableSkeleton rows={3} columns={3} />;
  if (versions.isError)
    return <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />;
  if (versions.data.length === 0)
    return (
      <EmptyState
        className="mt-4"
        icon={HistoryIcon}
        title="Not published yet"
        description="Publishing compiles the workflow to BPMN and deploys it to the workflow engine as an immutable version."
      />
    );
  const current = versions.data.find((version) => version.number === shown) ?? versions.data[0];
  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <ul className="space-y-1" aria-label="Versions">
        {versions.data.map((version) => (
          <li key={version.id}>
            <button
              type="button"
              onClick={() => setShown(version.number)}
              className="w-full rounded-md border px-3 py-2 text-left text-sm aria-[current=true]:border-primary"
              aria-current={current?.number === version.number}
            >
              <span className="font-medium">Version {version.number}</span>
              <span className="block text-xs text-muted-foreground">
                {formatDateTime(version.published_at)} · {version.checksum.slice(0, 12)}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {current?.bpmn && (
        <Suspense fallback={<Skeleton className="h-[560px]" />}>
          <BpmnViewer xml={current.bpmn} />
        </Suspense>
      )}
    </div>
  );
}

function Runs({
  workspaceId,
  workspaceSlug,
  workflowId,
}: {
  workspaceId: string;
  workspaceSlug: string;
  workflowId: string;
}) {
  const { orgPath } = useOrg();
  const runs = useQuery({
    queryKey: workflowKeys.runs(workflowId),
    queryFn: () => workflowsApi.runs(workspaceId, workflowId),
    refetchInterval: (query) =>
      query.state.data?.some((run) => run.status === "running") ? 5000 : false,
  });
  if (runs.isPending) return <TableSkeleton rows={3} columns={4} />;
  if (runs.isError) return <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />;
  if (runs.data.length === 0)
    return (
      <EmptyState
        className="mt-4"
        icon={ListTreeIcon}
        title="No runs yet"
        description="Publish the workflow, then start a run."
      />
    );
  return (
    <div className="mt-4 rounded-xl border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Run</TableHead>
            <TableHead>Version</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Started</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.data.map((run) => (
            <TableRow key={run.id}>
              <TableCell>
                <Link
                  className="font-mono text-sm hover:underline"
                  to={orgPath(`w/${workspaceSlug}/workflow-runs/${run.id}`)}
                >
                  {shortId(run.id)}
                </Link>
              </TableCell>
              <TableCell>v{run.version}</TableCell>
              <TableCell>
                <Badge variant={RUN_STATUS[run.status].variant}>
                  {RUN_STATUS[run.status].label}
                </Badge>
              </TableCell>
              <TableCell className="text-sm text-muted-foreground">
                {formatRelative(run.started_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function RunDialog({
  open,
  onOpenChange,
  workspaceId,
  workspaceSlug,
  workflow,
  inputs,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  workspaceSlug: string;
  workflow: Workflow;
  inputs: string[];
}) {
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>({});
  // One key per dialog opening: a double submit or a retried request starts the run only once.
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());
  const start = useMutation({
    mutationFn: () =>
      workflowsApi.start(workspaceId, workflow.id, {
        inputs: values,
        idempotency_key: idempotencyKey,
      }),
    onSuccess: (run) => {
      void queryClient.invalidateQueries({ queryKey: workflowKeys.runs(workflow.id) });
      onOpenChange(false);
      setIdempotencyKey(crypto.randomUUID());
      void navigate(orgPath(`w/${workspaceSlug}/workflow-runs/${run.id}`));
    },
    onError: (error) => toastError(error),
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    start.mutate();
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Run {workflow.name}</DialogTitle>
            <DialogDescription>
              Version {workflow.latest_version}. Every node runs with your permissions; a run
              started from this session stops if you sign out. Use an API key for long unattended
              runs.
            </DialogDescription>
          </DialogHeader>
          {inputs.length === 0 && (
            <p className="text-sm text-muted-foreground">This workflow has no inputs.</p>
          )}
          {inputs.map((name) => (
            <div key={name} className="grid gap-1">
              <Label htmlFor={`input-${name}`} className="font-mono">
                {name}
              </Label>
              <Textarea
                id={`input-${name}`}
                rows={2}
                value={values[name] ?? ""}
                onChange={(event) => setValues({ ...values, [name]: event.target.value })}
              />
            </div>
          ))}
          <DialogFooter>
            <Button type="submit" disabled={start.isPending}>
              <PlayIcon /> Start run
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
