/** Pure helpers between the workflow graph JSON (ADR-0036) and the editor's React Flow state. */
import type {
  Activity,
  EdgeKind,
  GraphEdge,
  GraphNode,
  NodeKind,
  NodeTypeInfo,
  WorkflowGraph,
} from "@/lib/api/workflows";

export type NodeState = "idle" | "active" | "completed" | "failed";

/** The edge kind a new connection gets, given the source node and the edges it already has. */
export function nextEdgeKind(
  sourceKind: NodeKind | undefined,
  targetType: string | undefined,
  existing: GraphEdge[],
): EdgeKind {
  const used = new Set(existing.map((edge) => edge.kind ?? "next"));
  if (sourceKind === "task" && targetType === "error_handler") return "error";
  if (sourceKind === "condition") return used.has("true") ? "false" : "true";
  if (sourceKind === "approval") return used.has("approved") ? "rejected" : "approved";
  if (sourceKind === "switch") return "case";
  return "next";
}

/** The kinds a user can pick for an existing edge from this source. */
export function edgeKindOptions(sourceKind: NodeKind | undefined): EdgeKind[] {
  switch (sourceKind) {
    case "condition":
      return ["true", "false"];
    case "approval":
      return ["approved", "rejected"];
    case "switch":
      return ["case"];
    case "task":
      return ["next", "error"];
    default:
      return ["next"];
  }
}

export function edgeLabel(edge: GraphEdge): string {
  const kind = edge.kind ?? "next";
  if (kind === "next") return "";
  if (kind === "case") return edge.case ? `case ${edge.case}` : "case ?";
  return kind;
}

/** A lowercase identifier unique in the graph: `<type>`, `<type>_2`, ... (IDs are `[a-z0-9_]`). */
export function newNodeId(type: string, nodes: Pick<GraphNode, "id">[]): string {
  const taken = new Set(nodes.map((node) => node.id));
  const base = type.replace(/[^a-z0-9_]/g, "_");
  if (!taken.has(base)) return base;
  for (let index = 2; ; index += 1) {
    const candidate = `${base}_${index}`;
    if (!taken.has(candidate)) return candidate;
  }
}

/** A node of the given type with the catalog's default timeout and retry policy. */
export function createNode(
  info: NodeTypeInfo,
  nodes: GraphNode[],
  position: { x: number; y: number },
): GraphNode {
  const node: GraphNode = {
    id: newNodeId(info.type, nodes),
    type: info.type,
    label: info.label,
    config: {},
    position,
  };
  if (info.default_timeout_seconds > 0) node.timeout_seconds = info.default_timeout_seconds;
  if (info.default_retries > 0)
    node.retry = { max_attempts: info.default_retries, backoff_seconds: 5 };
  return node;
}

/** Remove a node and every edge touching it. */
export function removeNode(graph: WorkflowGraph, nodeId: string): WorkflowGraph {
  return {
    ...graph,
    nodes: graph.nodes.filter((node) => node.id !== nodeId),
    edges: graph.edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
  };
}

export function connect(
  graph: WorkflowGraph,
  source: string,
  target: string,
  kinds: Map<string, NodeKind>,
  types: Map<string, string>,
): WorkflowGraph {
  if (source === target) return graph;
  if (graph.edges.some((edge) => edge.source === source && edge.target === target)) return graph;
  const outgoing = graph.edges.filter((edge) => edge.source === source);
  const kind = nextEdgeKind(kinds.get(source), types.get(target), outgoing);
  const edge: GraphEdge = { id: `${source}__${target}`, source, target, kind };
  if (kind === "case") edge.case = "";
  return { ...graph, edges: [...graph.edges, edge] };
}

/**
 * Node states from the Flowable activity history. Flowable activity IDs are the node IDs; generated helper
 * elements (`<node>__wait` for the Human Approval's message catch, `<node>__gw` gateways) map back to the node.
 */
export function nodeStates(
  activities: Activity[] | undefined,
  nodeIds: string[],
  failedNode?: string | null,
): Map<string, NodeState> {
  const states = new Map<string, NodeState>();
  const ids = new Set(nodeIds);
  for (const activity of activities ?? []) {
    const id = ids.has(activity.id) ? activity.id : activity.id.replace(/__(wait|gw)$/, "");
    if (!ids.has(id)) continue;
    const state: NodeState = activity.ended_at ? "completed" : "active";
    if (states.get(id) !== "active") states.set(id, state);
  }
  if (failedNode && ids.has(failedNode)) states.set(failedNode, "failed");
  return states;
}

export function emptyGraph(): WorkflowGraph {
  return {
    inputs: [],
    outputs: [],
    nodes: [
      { id: "start", type: "start", label: "Start", config: {}, position: { x: 0, y: 0 } },
      { id: "end", type: "end", label: "End", config: {}, position: { x: 400, y: 0 } },
    ],
    edges: [{ id: "start__end", source: "start", target: "end", kind: "next" }],
  };
}
