import { describe, expect, it } from "vitest";

import {
  connect,
  createNode,
  edgeKindOptions,
  emptyGraph,
  newNodeId,
  nextEdgeKind,
  nodeStates,
  removeNode,
} from "@/features/workflows/graph";
import { type FeatureFlag, flagEnabled, type NodeTypeInfo } from "@/lib/api/workflows";

const llm: NodeTypeInfo = {
  type: "llm",
  label: "LLM",
  kind: "task",
  category: "AI",
  description: "",
  config: [],
  inputs: "",
  outputs: "",
  permissions: ["model:invoke"],
  default_timeout_seconds: 120,
  max_timeout_seconds: 900,
  default_retries: 2,
  external_write: false,
};

describe("workflow graph helpers", () => {
  it("picks the edge kind from the source node", () => {
    expect(nextEdgeKind("condition", "llm", [])).toBe("true");
    expect(
      nextEdgeKind("condition", "llm", [{ id: "a", source: "c", target: "x", kind: "true" }]),
    ).toBe("false");
    expect(nextEdgeKind("approval", "end", [])).toBe("approved");
    expect(nextEdgeKind("switch", "end", [])).toBe("case");
    expect(nextEdgeKind("task", "error_handler", [])).toBe("error");
    expect(nextEdgeKind("task", "end", [])).toBe("next");
    expect(edgeKindOptions("approval")).toEqual(["approved", "rejected"]);
  });

  it("creates unique identifiers and nodes with the catalog defaults", () => {
    expect(newNodeId("llm", [{ id: "llm" }, { id: "llm_2" }])).toBe("llm_3");
    expect(newNodeId("start", [])).toBe("start");
    const node = createNode(llm, [{ id: "llm", type: "llm" }], { x: 10, y: 20 });
    expect(node).toEqual({
      id: "llm_2",
      type: "llm",
      label: "LLM",
      config: {},
      position: { x: 10, y: 20 },
      timeout_seconds: 120,
      retry: { max_attempts: 2, backoff_seconds: 5 },
    });
    expect(createNode({ ...llm, default_retries: 0 }, [], { x: 0, y: 0 }).retry).toBeUndefined();
  });

  it("connects without duplicates or self-loops and removes nodes with their edges", () => {
    const graph = emptyGraph();
    const kinds = new Map([
      ["start", "start" as const],
      ["end", "end" as const],
    ]);
    const types = new Map([
      ["start", "start"],
      ["end", "end"],
    ]);
    expect(connect(graph, "start", "end", kinds, types)).toBe(graph);
    expect(connect(graph, "end", "end", kinds, types)).toBe(graph);
    const removed = removeNode(graph, "end");
    expect(removed.nodes.map((node) => node.id)).toEqual(["start"]);
    expect(removed.edges).toEqual([]);
  });

  it("maps the Flowable activity history to node states", () => {
    const states = nodeStates(
      [
        { id: "start", type: "startEvent", name: null, started_at: "t", ended_at: "t" },
        { id: "review", type: "serviceTask", name: null, started_at: "t", ended_at: "t" },
        {
          id: "review__wait",
          type: "intermediateCatchEvent",
          name: null,
          started_at: "t",
          ended_at: null,
        },
        { id: "unknown_x", type: "serviceTask", name: null, started_at: "t", ended_at: "t" },
      ],
      ["start", "review", "ship"],
      "ship",
    );
    expect(Object.fromEntries(states)).toEqual({
      start: "completed",
      review: "active",
      ship: "failed",
    });
  });

  it("resolves feature flags with workspace overrides", () => {
    const flags: FeatureFlag[] = [
      {
        key: "workflows",
        description: "",
        default: true,
        enabled: true,
        workspace_overrides: { w1: false },
      },
    ];
    expect(flagEnabled(flags, "workflows", "w1")).toBe(false);
    expect(flagEnabled(flags, "workflows", "w2")).toBe(true);
    expect(flagEnabled(flags, "unknown", "w1")).toBe(true);
    expect(flagEnabled(undefined, "workflows", "w1")).toBe(true);
  });
});
