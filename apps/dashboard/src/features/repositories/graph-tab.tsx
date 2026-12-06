import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileCodeIcon, NetworkIcon, TriangleAlertIcon, XIcon } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { graphLegend, PROVENANCE_DESCRIPTIONS } from "@/features/repositories/graph-style";
import type { RepositoryTabProps } from "@/features/repositories/tab-props";
import {
  type GraphLevel,
  type GraphNode,
  type GraphParams,
  repositoriesApi,
  repositoryKeys,
} from "@/lib/api/repositories";
import { cn } from "@/lib/utils";

// React Flow loads on first use, in its own chunk.
const GraphCanvas = lazy(() =>
  import("@/features/repositories/graph-canvas").then((module) => ({
    default: module.GraphCanvas,
  })),
);

const MAX_NODES = 500;

interface Focus {
  id: string;
  label: string;
}

function Legend({ nodes }: { nodes: GraphNode[] }) {
  const entries = graphLegend(nodes);
  return (
    <ul aria-label="Legend" className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      {entries.map((entry) => (
        <li key={`${entry.kind}-${entry.key}`} className="flex items-center gap-1.5">
          {entry.kind === "node" ? (
            <span
              aria-hidden
              className="inline-block size-3 rounded-sm border-2"
              style={{ borderColor: entry.color }}
            />
          ) : (
            <svg aria-hidden width="28" height="6" className="overflow-visible">
              <line
                x1="0"
                y1="3"
                x2="28"
                y2="3"
                strokeWidth="1.5"
                className={entry.dashed ? "stroke-warning" : "stroke-muted-foreground"}
                strokeDasharray={entry.dashed ? "6 4" : undefined}
              />
            </svg>
          )}
          <span
            title={
              entry.kind === "edge"
                ? PROVENANCE_DESCRIPTIONS[entry.key as "static" | "inferred"]
                : undefined
            }
          >
            {entry.label}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function GraphTab({ repository, version, openFile }: RepositoryTabProps) {
  const [level, setLevel] = useState<GraphLevel>("file");
  const [focus, setFocus] = useState<Focus | null>(null);
  const [depth, setDepth] = useState(1);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const params: GraphParams =
    level === "file"
      ? { level, limit: MAX_NODES }
      : { level, depth, limit: MAX_NODES, ...(focus ? { focus: focus.id } : {}) };
  const graph = useQuery({
    queryKey: repositoryKeys.graph(repository.id, version.id, params),
    queryFn: () => repositoriesApi.graph(repository.id, params),
    placeholderData: keepPreviousData,
  });

  function onNodeClick(node: GraphNode) {
    setSelected(node);
    if (node.kind === "dependency") return; // external: nothing to focus on
    // Clicking focuses the node: a file opens its symbols, a symbol its neighbourhood.
    setFocus({ id: node.id, label: node.kind === "file" ? (node.path ?? node.label) : node.label });
    setLevel("symbol");
  }

  const data = graph.data;
  const focusIds = useMemo(() => {
    if (!focus || !data) return [];
    return data.nodes.some((node) => node.id === focus.id)
      ? [focus.id]
      : nodesIn(data.nodes, focus.label);
  }, [focus, data]);
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <div
          role="radiogroup"
          aria-label="Graph level"
          className="inline-flex rounded-md border p-0.5"
        >
          {(["file", "symbol"] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={level === value}
              onClick={() => {
                setLevel(value);
                if (value === "file") setFocus(null);
              }}
              className={cn(
                "rounded-[5px] px-3 py-1 text-sm",
                level === value
                  ? "bg-secondary font-medium text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {value === "file" ? "Files" : "Symbols"}
            </button>
          ))}
        </div>
        {level === "symbol" && (
          <>
            <div className="grid gap-1">
              <span className="text-xs text-muted-foreground" id="graph-depth-label">
                Depth
              </span>
              <Select value={String(depth)} onValueChange={(value) => setDepth(Number(value))}>
                <SelectTrigger className="h-8 w-24" aria-labelledby="graph-depth-label">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {[1, 2, 3].map((value) => (
                    <SelectItem key={value} value={String(value)}>
                      {value} {value === 1 ? "hop" : "hops"}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <p className="flex items-center gap-1.5 text-sm" data-testid="graph-focus">
              {focus ? (
                <>
                  <span className="text-muted-foreground">Focused on</span>
                  <span className="max-w-72 truncate font-mono text-xs">{focus.label}</span>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-6"
                    aria-label="Clear focus"
                    onClick={() => setFocus(null)}
                  >
                    <XIcon />
                  </Button>
                </>
              ) : (
                <span className="text-muted-foreground">
                  Most connected symbols · click a node to focus on it
                </span>
              )}
            </p>
          </>
        )}
        {data && (
          <p className="ml-auto text-xs text-muted-foreground tabular-nums">
            {data.nodes.length.toLocaleString("en")} nodes ·{" "}
            {data.edges.length.toLocaleString("en")} edges
          </p>
        )}
      </div>

      {graph.isPending ? (
        <Skeleton className="h-[600px]" role="status" aria-label="Loading graph" />
      ) : graph.isError ? (
        <ErrorState error={graph.error} onRetry={() => void graph.refetch()} />
      ) : data && data.nodes.length === 0 ? (
        <EmptyState
          icon={NetworkIcon}
          title={focus ? "Nothing is connected to this node" : "No relationships found"}
          description={
            level === "file"
              ? "Only Python, JavaScript, TypeScript, and Java files and dependency manifests appear in the file graph."
              : "Try another focus or a greater depth."
          }
        />
      ) : data ? (
        <>
          {data.truncated && (
            <p
              role="status"
              data-testid="graph-truncated"
              className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm"
            >
              <TriangleAlertIcon className="size-4 shrink-0 text-warning" />
              The graph is limited to {MAX_NODES} nodes and was truncated. Focus on a node (and
              lower the depth) to see a complete neighbourhood.
            </p>
          )}
          <Legend nodes={data.nodes} />
          <Suspense
            fallback={<Skeleton className="h-[600px]" role="status" aria-label="Loading graph" />}
          >
            <GraphCanvas graph={data} focus={focusIds} onNodeClick={onNodeClick} />
          </Suspense>
          {selected && (
            <div
              className="flex flex-wrap items-center gap-2 text-sm"
              data-testid="graph-selection"
            >
              <span className="text-muted-foreground">Selected</span>
              <span className="font-mono text-xs">{selected.label}</span>
              {selected.path && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => openFile(selected.path ?? "", selected.line ?? null)}
                >
                  <FileCodeIcon /> Open in files
                </Button>
              )}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}

/** A focused file is not a node at symbol level: its symbols are (matched by path). */
function nodesIn(nodes: GraphNode[], path: string): string[] {
  return nodes.filter((node) => node.path === path).map((node) => node.id);
}
