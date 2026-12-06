/**
 * Visual encoding of the code graph: node colors by kind, edge styles by provenance (ADR-0031), and a
 * deterministic layered layout (no layout library: dependencies are kept to what is needed).
 */

import type { CodeGraph, GraphEdge, GraphNode } from "@/lib/api/repositories";

/** Mid-tone colors that read on light and dark backgrounds. */
export const NODE_KIND_COLORS: Record<string, string> = {
  file: "#64748b",
  module: "#6366f1",
  class: "#8b5cf6",
  function: "#0ea5e9",
  method: "#06b6d4",
  endpoint: "#10b981",
  model: "#f59e0b",
  test: "#ec4899",
  dependency: "#f97316",
};
const OTHER_COLOR = "#94a3b8";

export const NODE_KIND_LABELS: Record<string, string> = {
  file: "File",
  module: "Module",
  class: "Class",
  function: "Function",
  method: "Method",
  endpoint: "Endpoint",
  model: "Database model",
  test: "Test",
  dependency: "Dependency",
};

export function nodeColor(kind: string): string {
  return NODE_KIND_COLORS[kind] ?? OTHER_COLOR;
}

export interface EdgeStyle {
  /** Inferred relationships are dashed; static ones are solid. */
  dashed: boolean;
  strokeDasharray: string | undefined;
  strokeWidth: number;
  /** Shown as the edge's tooltip. */
  tooltip: string;
}

export const PROVENANCE_DESCRIPTIONS = {
  static: "Static: resolved from syntax and imports",
  inferred: "Inferred: a name-based guess (confidence 0.6 or less)",
} as const;

/** Style and tooltip of an edge: static solid, inferred dashed with its confidence. */
export function edgeStyle(edge: GraphEdge): EdgeStyle {
  const relationships = edge.weight && edge.weight > 1 ? ` · ${edge.weight} relationships` : "";
  if (edge.provenance === "inferred")
    return {
      dashed: true,
      strokeDasharray: "6 4",
      strokeWidth: 1.25,
      tooltip: `${edge.kind} · inferred · confidence ${edge.confidence.toFixed(2)}${relationships}`,
    };
  return {
    dashed: false,
    strokeDasharray: undefined,
    strokeWidth: edge.weight && edge.weight > 1 ? Math.min(1.5 + Math.log2(edge.weight), 4) : 1.5,
    tooltip: `${edge.kind} · static${relationships}`,
  };
}

export interface LegendEntry {
  kind: "node" | "edge";
  key: string;
  label: string;
  color?: string;
  dashed?: boolean;
}

/** Legend entries for the node kinds present in a graph, plus both edge provenances. */
export function graphLegend(nodes: GraphNode[]): LegendEntry[] {
  const kinds = [...new Set(nodes.map((node) => node.kind))].sort(
    (a, b) =>
      Object.keys(NODE_KIND_COLORS).indexOf(a) - Object.keys(NODE_KIND_COLORS).indexOf(b) ||
      a.localeCompare(b),
  );
  return [
    ...kinds.map((kind) => ({
      kind: "node" as const,
      key: kind,
      label: NODE_KIND_LABELS[kind] ?? kind,
      color: nodeColor(kind),
    })),
    { kind: "edge", key: "static", label: "Static (verified)", dashed: false },
    { kind: "edge", key: "inferred", label: "Inferred (heuristic)", dashed: true },
  ];
}

export const NODE_WIDTH = 220;
export const NODE_HEIGHT = 44;
const COLUMN_GAP = 320;
const ROW_GAP = 60;
const MAX_ROWS = 24;

export interface Positioned {
  id: string;
  x: number;
  y: number;
}

function place(columns: string[][]): Positioned[] {
  const positions: Positioned[] = [];
  let x = 0;
  for (const column of columns) {
    // Very tall layers wrap into several sub-columns.
    const wraps = Math.max(1, Math.ceil(column.length / MAX_ROWS));
    const rows = Math.ceil(column.length / wraps);
    const height = (rows - 1) * ROW_GAP;
    column.forEach((id, index) => {
      positions.push({
        id,
        x: x + Math.floor(index / rows) * (NODE_WIDTH + 40),
        y: (index % rows) * ROW_GAP - height / 2,
      });
    });
    x += COLUMN_GAP + (wraps - 1) * (NODE_WIDTH + 40);
  }
  return positions;
}

function byPath(nodes: Map<string, GraphNode>) {
  return (a: string, b: string) => {
    const left = nodes.get(a);
    const right = nodes.get(b);
    return (
      (left?.path ?? left?.label ?? "").localeCompare(right?.path ?? right?.label ?? "") ||
      (left?.line ?? 0) - (right?.line ?? 0) ||
      a.localeCompare(b)
    );
  };
}

/**
 * Around a focus: columns by distance from the focused nodes. Otherwise a layered layout along edge
 * direction (an importer left of what it imports); cycles are broken at back edges.
 */
export function layoutGraph(
  graph: Pick<CodeGraph, "nodes" | "edges">,
  focus?: string[],
): Positioned[] {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const compare = byPath(nodes);
  const seeds = (focus ?? []).filter((id) => nodes.has(id));

  if (seeds.length > 0) {
    const neighbours = new Map<string, Set<string>>();
    for (const edge of graph.edges) {
      if (!nodes.has(edge.source) || !nodes.has(edge.target)) continue;
      if (!neighbours.has(edge.source)) neighbours.set(edge.source, new Set());
      if (!neighbours.has(edge.target)) neighbours.set(edge.target, new Set());
      neighbours.get(edge.source)?.add(edge.target);
      neighbours.get(edge.target)?.add(edge.source);
    }
    const distance = new Map(seeds.map((id) => [id, 0]));
    const queue = [...seeds];
    while (queue.length) {
      const current = queue.shift() as string;
      for (const next of neighbours.get(current) ?? []) {
        if (distance.has(next)) continue;
        distance.set(next, (distance.get(current) ?? 0) + 1);
        queue.push(next);
      }
    }
    const far = Math.max(0, ...distance.values()) + 1;
    const columns: string[][] = [];
    for (const id of nodes.keys()) {
      const column = distance.get(id) ?? far;
      (columns[column] ??= []).push(id);
    }
    return place(columns.filter(Boolean).map((column) => column.sort(compare)));
  }

  // Layered layout: drop back edges found by a depth-first search, then longest path from the sources.
  const outgoing = new Map<string, string[]>();
  for (const edge of graph.edges) {
    if (!nodes.has(edge.source) || !nodes.has(edge.target) || edge.source === edge.target) continue;
    const list = outgoing.get(edge.source) ?? [];
    list.push(edge.target);
    outgoing.set(edge.source, list);
  }
  const state = new Map<string, 1 | 2>();
  const forward = new Map<string, string[]>();
  const ordered = [...nodes.keys()].sort(compare);
  for (const start of ordered) {
    if (state.has(start)) continue;
    const stack: [string, number][] = [[start, 0]];
    state.set(start, 1);
    while (stack.length) {
      const top = stack[stack.length - 1] as [string, number];
      const [id, index] = top;
      const targets = outgoing.get(id) ?? [];
      if (index < targets.length) {
        top[1] += 1;
        const target = targets[index] as string;
        if (state.get(target) === 1) continue; // back edge: ignored for layering
        const list = forward.get(id) ?? [];
        list.push(target);
        forward.set(id, list);
        if (!state.has(target)) {
          state.set(target, 1);
          stack.push([target, 0]);
        }
      } else {
        state.set(id, 2);
        stack.pop();
      }
    }
  }
  const indegree = new Map(ordered.map((id) => [id, 0]));
  for (const targets of forward.values())
    for (const target of targets) indegree.set(target, (indegree.get(target) ?? 0) + 1);
  const layer = new Map<string, number>();
  const queue = ordered.filter((id) => indegree.get(id) === 0);
  for (const id of queue) layer.set(id, 0);
  while (queue.length) {
    const id = queue.shift() as string;
    for (const target of forward.get(id) ?? []) {
      layer.set(target, Math.max(layer.get(target) ?? 0, (layer.get(id) ?? 0) + 1));
      indegree.set(target, (indegree.get(target) ?? 0) - 1);
      if (indegree.get(target) === 0) queue.push(target);
    }
  }
  const columns: string[][] = [];
  for (const id of ordered) (columns[layer.get(id) ?? 0] ??= []).push(id);
  return place(columns.filter(Boolean));
}
