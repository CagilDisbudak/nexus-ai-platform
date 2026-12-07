/** The workflow graph drawn with React Flow: editable in the editor, read-only with node states for runs. */
import "@xyflow/react/dist/style.css";

import {
  Background,
  Controls,
  type Edge,
  Handle,
  MarkerType,
  MiniMap,
  type Node,
  type NodeChangeset,
  type EdgeChangeset,
  type Connection,
  type NodeProps,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { AlertTriangleIcon } from "lucide-react";
import { useMemo } from "react";

import { edgeLabel, type NodeState } from "@/features/workflows/graph";
import { useThemeStore } from "@/lib/theme";
import type { NodeTypeInfo, WorkflowGraph } from "@/lib/api/workflows";
import { cn } from "@/lib/utils";

type FlowNodeData = {
  label: string;
  typeLabel: string;
  kind: string;
  problems: number;
  state: NodeState;
  selected: boolean;
};
type FlowNode = Node<FlowNodeData, "workflow">;

const STATE_CLASS: Record<NodeState, string> = {
  idle: "border-border",
  active: "border-info bg-info/10 ring-4 ring-info/40",
  completed: "border-success",
  failed: "border-destructive ring-2 ring-destructive/40",
};

function WorkflowNodeView({ data }: NodeProps<FlowNode>) {
  const round = data.kind === "start" || data.kind === "end";
  const diamond = ["condition", "switch", "parallel", "join"].includes(data.kind);
  return (
    <div
      className={cn(
        "min-w-36 border-2 bg-card px-3 py-2 text-card-foreground shadow-sm",
        round ? "rounded-full text-center" : diamond ? "rounded-md border-dashed" : "rounded-md",
        STATE_CLASS[data.state],
        data.selected && "outline-2 outline-offset-2 outline-primary",
      )}
      data-state={data.state}
    >
      {data.kind !== "start" && <Handle type="target" position={Position.Left} />}
      <div className="text-[10px] tracking-wide text-muted-foreground uppercase">
        {data.typeLabel}
      </div>
      <div className="flex items-center gap-1 text-sm font-medium">
        {data.label}
        {data.problems > 0 && (
          <AlertTriangleIcon
            className="size-3.5 text-warning"
            aria-label={`${data.problems} problems`}
          />
        )}
      </div>
      {data.kind !== "end" && <Handle type="source" position={Position.Right} />}
    </div>
  );
}

const nodeTypes = { workflow: WorkflowNodeView };

export function WorkflowCanvas({
  graph,
  catalog,
  states,
  problemsByNode,
  selected,
  editable = false,
  onSelect,
  onMove,
  onRemoveNodes,
  onRemoveEdges,
  onConnect,
  className,
}: {
  graph: WorkflowGraph;
  catalog: NodeTypeInfo[];
  states?: Map<string, NodeState>;
  problemsByNode?: Map<string, number>;
  selected?: string | null;
  editable?: boolean;
  onSelect?: (id: string | null) => void;
  onMove?: (id: string, position: { x: number; y: number }) => void;
  onRemoveNodes?: (ids: string[]) => void;
  onRemoveEdges?: (ids: string[]) => void;
  onConnect?: (source: string, target: string) => void;
  className?: string;
}) {
  const theme = useThemeStore((state) => state.theme);
  const info = useMemo(() => new Map(catalog.map((item) => [item.type, item])), [catalog]);
  const nodes: FlowNode[] = graph.nodes.map((node, index) => {
    const type = info.get(node.type);
    return {
      id: node.id,
      type: "workflow",
      position: node.position ?? { x: index * 220, y: 0 },
      deletable: editable,
      draggable: editable,
      data: {
        label: node.label || node.id,
        typeLabel: type?.label ?? node.type,
        kind: type?.kind ?? "task",
        problems: problemsByNode?.get(node.id) ?? 0,
        state: states?.get(node.id) ?? "idle",
        selected: selected === node.id,
      },
    };
  });
  const edges: Edge[] = graph.edges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    label: edgeLabel(edge),
    deletable: editable,
    selected: selected === edge.id,
    animated: states?.get(edge.target) === "active",
    markerEnd: { type: MarkerType.ArrowClosed },
    style:
      edge.kind === "error" ? { strokeDasharray: "6 4", stroke: "var(--destructive)" } : undefined,
  }));

  function nodesChanged(changes: NodeChangeset<FlowNode>) {
    const removed: string[] = [];
    for (const change of changes.toArray()) {
      if (change.type === "position" && change.position) onMove?.(change.id, change.position);
      if (change.type === "remove") removed.push(change.id);
    }
    if (removed.length) onRemoveNodes?.(removed);
  }
  function edgesChanged(changes: EdgeChangeset<Edge>) {
    const removed = changes
      .toArray()
      .filter((change) => change.type === "remove")
      .map((change) => change.id);
    if (removed.length) onRemoveEdges?.(removed);
  }

  return (
    <div className={cn("h-[560px] rounded-xl border", className)} data-testid="workflow-canvas">
      <ReactFlow<FlowNode>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        forceColorMode={theme}
        fitView
        nodesConnectable={editable}
        onNodesChange={nodesChanged}
        onEdgesChange={edgesChanged}
        onConnect={(connection: Connection) => onConnect?.(connection.source, connection.target)}
        onNodeClick={(_event, node) => onSelect?.(node.id)}
        onEdgeClick={(_event, edge) => onSelect?.(edge.id)}
        onPaneClick={() => onSelect?.(null)}
        deleteKeyCode={editable ? ["Backspace", "Delete"] : null}
      >
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable style={{ width: 140, height: 90 }} />
      </ReactFlow>
    </div>
  );
}
