/**
 * The code graph drawn with React Flow. Loaded lazily (graph-tab.tsx), so React Flow is code-split from
 * the rest of the dashboard.
 */

import "@xyflow/react/dist/style.css";

import {
  Background,
  BaseEdge,
  Controls,
  type Edge,
  type EdgeProps,
  getBezierPath,
  Handle,
  MarkerType,
  MiniMap,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { useMemo } from "react";

import {
  edgeStyle,
  type EdgeStyle,
  layoutGraph,
  NODE_HEIGHT,
  NODE_KIND_LABELS,
  NODE_WIDTH,
  nodeColor,
} from "@/features/repositories/graph-style";
import type { CodeGraph, GraphNode } from "@/lib/api/repositories";
import { useThemeStore } from "@/lib/theme";
import { cn } from "@/lib/utils";

type CodeNodeData = { node: GraphNode; focused: boolean; color: string };
type CodeNode = Node<CodeNodeData, "code">;
type CodeEdgeData = { style: EdgeStyle; provenance: string };
type CodeEdge = Edge<CodeEdgeData, "code">;

function shortLabel(node: GraphNode): string {
  if (node.kind === "file" && node.path) return node.path.split("/").pop() ?? node.label;
  return node.label;
}

function CodeNodeView({ data }: NodeProps<CodeNode>) {
  const { node, focused, color } = data;
  const detail =
    node.kind === "file" || node.kind === "dependency"
      ? node.kind === "file"
        ? node.path?.split("/").slice(0, -1).join("/") || "/"
        : "external dependency"
      : `${node.path ?? ""}${node.line ? `:${node.line}` : ""}`;
  return (
    <div
      title={`${NODE_KIND_LABELS[node.kind] ?? node.kind}: ${node.path ?? node.label}${node.line ? `:${node.line}` : ""}`}
      data-testid="graph-node"
      data-kind={node.kind}
      className={cn(
        "flex flex-col justify-center rounded-md border-2 bg-card px-2 text-left text-card-foreground shadow-xs",
        node.kind !== "dependency" && "cursor-pointer",
        focused && "ring-2 ring-primary ring-offset-1 ring-offset-background",
      )}
      style={{ borderColor: color, width: NODE_WIDTH, height: NODE_HEIGHT }}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} className="opacity-0" />
      <span className="truncate font-mono text-[11px] font-medium">{shortLabel(node)}</span>
      <span className="truncate text-[10px] text-muted-foreground">{detail}</span>
      <Handle type="source" position={Position.Right} isConnectable={false} className="opacity-0" />
    </div>
  );
}

function CodeEdgeView({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  data,
}: EdgeProps<CodeEdge>) {
  const [path] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
  });
  const style = data?.style;
  return (
    <g data-testid="graph-edge" data-provenance={data?.provenance}>
      <title>{style?.tooltip}</title>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        style={{
          strokeDasharray: style?.strokeDasharray,
          strokeWidth: style?.strokeWidth,
          stroke: style?.dashed ? "var(--color-warning)" : "var(--color-muted-foreground)",
        }}
      />
    </g>
  );
}

const nodeTypes = { code: CodeNodeView };
const edgeTypes = { code: CodeEdgeView };

export interface GraphCanvasProps {
  graph: CodeGraph;
  /** IDs of focused nodes: laid out first and highlighted. */
  focus: string[];
  onNodeClick: (node: GraphNode) => void;
  height?: number;
}

export function GraphCanvas({ graph, focus, onNodeClick, height = 600 }: GraphCanvasProps) {
  const theme = useThemeStore((state) => state.theme);
  const { nodes, edges } = useMemo(() => {
    const focused = new Set(focus);
    const positions = new Map(layoutGraph(graph, focus).map((item) => [item.id, item]));
    const flowNodes: CodeNode[] = graph.nodes.map((node) => ({
      id: node.id,
      type: "code",
      position: { x: positions.get(node.id)?.x ?? 0, y: positions.get(node.id)?.y ?? 0 },
      data: { node, focused: focused.has(node.id), color: nodeColor(node.kind) },
      draggable: false,
      connectable: false,
    }));
    const flowEdges: CodeEdge[] = graph.edges.map((edge, index) => ({
      id: `${edge.source}->${edge.target}:${edge.kind}:${index}`,
      source: edge.source,
      target: edge.target,
      type: "code",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
      data: { style: edgeStyle(edge), provenance: edge.provenance },
    }));
    return { nodes: flowNodes, edges: flowEdges };
  }, [graph, focus]);

  return (
    <div
      className="overflow-hidden rounded-md border"
      style={{ height }}
      data-testid="graph-canvas"
      aria-label={`Code graph with ${graph.nodes.length} nodes and ${graph.edges.length} edges`}
      role="figure"
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        forceColorMode={theme}
        fitView
        fitViewOptions={{ padding: 0.15, maxZoom: 1.2 }}
        minZoom={0.05}
        maxZoom={2}
        nodesDraggable={false}
        nodesConnectable={false}
        edgesFocusable={false}
        onlyRenderVisibleElements
        onNodeClick={(_, node) => onNodeClick(node.data.node)}
      >
        <Background gap={24} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable nodeColor={(node: CodeNode) => node.data.color} />
      </ReactFlow>
    </div>
  );
}
