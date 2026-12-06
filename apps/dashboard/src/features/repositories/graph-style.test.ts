import { describe, expect, it } from "vitest";

import {
  edgeStyle,
  graphLegend,
  layoutGraph,
  NODE_KIND_COLORS,
  nodeColor,
} from "@/features/repositories/graph-style";
import type { GraphEdge, GraphNode } from "@/lib/api/repositories";

function node(id: string, kind = "file", path: string | null = `${id}.py`): GraphNode {
  return { id, kind, label: id, path, language: "python" };
}

function edge(source: string, target: string, overrides: Partial<GraphEdge> = {}): GraphEdge {
  return { source, target, kind: "IMPORTS", provenance: "static", confidence: 1, ...overrides };
}

describe("edgeStyle", () => {
  it("draws static relationships solid", () => {
    const style = edgeStyle(edge("a", "b"));
    expect(style.dashed).toBe(false);
    expect(style.strokeDasharray).toBeUndefined();
    expect(style.tooltip).toBe("IMPORTS · static");
  });

  it("draws inferred relationships dashed, with their confidence in the tooltip", () => {
    const style = edgeStyle(
      edge("a", "b", { kind: "CALLS", provenance: "inferred", confidence: 0.45 }),
    );
    expect(style.dashed).toBe(true);
    expect(style.strokeDasharray).toBe("6 4");
    expect(style.tooltip).toBe("CALLS · inferred · confidence 0.45");
  });

  it("mentions aggregated file-level relationships and thickens static edges", () => {
    const single = edgeStyle(edge("a", "b"));
    const many = edgeStyle(edge("a", "b", { weight: 4 }));
    expect(many.tooltip).toBe("IMPORTS · static · 4 relationships");
    expect(many.strokeWidth).toBeGreaterThan(single.strokeWidth);
    expect(
      edgeStyle(edge("a", "b", { provenance: "inferred", confidence: 0.6, weight: 3 })).tooltip,
    ).toBe("IMPORTS · inferred · confidence 0.60 · 3 relationships");
  });
});

describe("graphLegend and node colors", () => {
  it("lists the node kinds present (in a stable order) and both provenances", () => {
    const legend = graphLegend([node("t", "test"), node("f"), node("e", "endpoint"), node("f2")]);
    expect(legend.map((entry) => entry.key)).toEqual([
      "file",
      "endpoint",
      "test",
      "static",
      "inferred",
    ]);
    expect(legend.find((entry) => entry.key === "endpoint")?.color).toBe(NODE_KIND_COLORS.endpoint);
    expect(legend.find((entry) => entry.key === "static")).toMatchObject({
      kind: "edge",
      dashed: false,
    });
    expect(legend.find((entry) => entry.key === "inferred")).toMatchObject({
      kind: "edge",
      dashed: true,
    });
  });

  it("colors kinds distinctly and falls back for unknown kinds", () => {
    const colors = Object.keys(NODE_KIND_COLORS).map(nodeColor);
    expect(new Set(colors).size).toBe(colors.length);
    expect(nodeColor("something-new")).toMatch(/^#[0-9a-f]{6}$/);
  });
});

describe("layoutGraph", () => {
  it("places an importer left of what it imports, and tolerates cycles", () => {
    const nodes = [
      node("views"),
      node("services"),
      node("models"),
      node("dependency:django", "dependency", null),
    ];
    const edges = [
      edge("views", "services"),
      edge("services", "models"),
      edge("models", "views"), // a cycle
      edge("models", "dependency:django", { kind: "DEPENDS_ON" }),
    ];
    const x = Object.fromEntries(layoutGraph({ nodes, edges }).map((item) => [item.id, item.x]));
    expect(Object.keys(x)).toHaveLength(4);
    // services -> models closes the cycle and is ignored for layering (the search starts at "models",
    // the first path in order); models also sits left of its external dependency.
    expect(x.models).toBeLessThan(x.views as number);
    expect(x.views).toBeLessThan(x.services as number);
    expect(x.models).toBeLessThan(x["dependency:django"] as number);
  });

  it("orders columns by distance from the focused nodes", () => {
    const nodes = [
      node("focus", "function"),
      node("near", "function"),
      node("far", "function"),
      node("alone", "class"),
    ];
    const edges = [
      edge("near", "focus", { kind: "CALLS" }),
      edge("far", "near", { kind: "CALLS" }),
    ];
    const x = Object.fromEntries(
      layoutGraph({ nodes, edges }, ["focus"]).map((item) => [item.id, item.x]),
    );
    expect(x.focus).toBe(0);
    expect(x.near).toBeGreaterThan(0);
    expect(x.far).toBeGreaterThan(x.near as number);
    expect(x.alone).toBeGreaterThan(x.far as number);
  });
});
