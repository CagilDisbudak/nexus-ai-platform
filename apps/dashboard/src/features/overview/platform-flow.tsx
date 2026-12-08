import { ArrowUpRightIcon, CheckIcon, LockIcon } from "lucide-react";
import type * as React from "react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { useOrg } from "@/features/organizations/org-context";
import type { OverviewData } from "@/features/overview/overview-data";
import type { Workspace } from "@/lib/api/types";
import { type I18n, useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type Tone = "live" | "model" | "waiting" | "failed" | "idle" | "locked";
type NodeId =
  | "api"
  | "dashboard"
  | "control"
  | "agents"
  | "workflows"
  | "gateway"
  | "knowledge"
  | "tools"
  | "models"
  | "people";

interface FlowNode {
  id: NodeId;
  column: number;
  title: string;
  /** What the figure means, or null while it loads. */
  metric: string | null;
  tone: Tone;
  description: string;
  to?: string;
}

const COLUMNS = ["Entry", "Control plane", "Orchestration", "Capabilities", "Outcome"];

/** Request paths through the architecture (ARCHITECTURE.md §3). */
const EDGES: [NodeId, NodeId][] = [
  ["api", "control"],
  ["dashboard", "control"],
  ["control", "agents"],
  ["control", "workflows"],
  ["agents", "gateway"],
  ["agents", "knowledge"],
  ["agents", "tools"],
  ["workflows", "tools"],
  ["workflows", "people"],
  ["gateway", "models"],
  ["tools", "people"],
];

const GATES = ["Authenticate", "Authorize", "Budget", "Audit"];

const TONE_DOT: Record<Tone, string> = {
  live: "bg-p-signal shadow-[0_0_10px_var(--p-signal)]",
  model: "bg-p-iris shadow-[0_0_10px_var(--p-iris)]",
  waiting: "bg-p-amber shadow-[0_0_10px_var(--p-amber)]",
  failed: "bg-p-red shadow-[0_0_10px_var(--p-red)]",
  idle: "bg-panel-fg-2/50",
  locked: "bg-transparent ring-1 ring-panel-fg-2/50",
};
const TONE_BORDER: Record<Tone, string> = {
  live: "border-p-signal/35",
  model: "border-p-iris/40",
  waiting: "border-p-amber/45",
  failed: "border-p-red/50",
  idle: "border-panel-line",
  locked: "border-dashed border-panel-line",
};
const TONE_STROKE: Partial<Record<Tone, string>> = {
  live: "var(--p-signal)",
  model: "var(--p-iris)",
  waiting: "var(--p-amber)",
};

function buildNodes(data: OverviewData, memberCount: number, i18n: I18n, paths: Paths): FlowNode[] {
  const { t, tp, compact } = i18n;
  const { access } = data;
  const noAccess = t("No access");
  const pick = <T,>(
    allowed: boolean,
    query: { data?: T; isError: boolean },
    format: (value: T) => string,
  ): string | null =>
    !allowed
      ? noAccess
      : query.isError
        ? t("Unavailable")
        : query.data === undefined
          ? null
          : format(query.data);

  const keys = data.apiKeys.data?.count ?? 0;
  const health = data.health.data?.status;
  const running = data.running.data?.count ?? 0;
  const requests = data.usage.data?.totals.requests ?? 0;
  const enabledModels = data.models.data?.filter((model) => model.enabled).length ?? 0;
  const openCircuits =
    data.modelHealth.data?.providers.filter((provider) => provider.circuit.state === "open")
      .length ?? 0;
  const pending = data.approvals.data?.count ?? 0;
  const locked = (allowed: boolean, tone: Tone): Tone => (allowed ? tone : "locked");

  return [
    {
      id: "api",
      column: 0,
      title: t("API & SDK"),
      metric: pick(true, data.apiKeys, (page) =>
        tp(page.count, "{count} API key", "{count} API keys"),
      ),
      tone: keys > 0 ? "live" : "idle",
      description: t(
        "Applications call NexusAI with API keys scoped to an organization and workspace.",
      ),
      to: paths.apiKeys,
    },
    {
      id: "dashboard",
      column: 0,
      title: t("Dashboard"),
      metric: tp(memberCount, "{count} member", "{count} members"),
      tone: "live",
      description: t(
        "People sign in here; every action carries their identity into the audit trail.",
      ),
      to: paths.members,
    },
    {
      id: "control",
      column: 1,
      title: t("Control plane"),
      metric: data.health.isError
        ? t("Unreachable")
        : data.health.data
          ? `v${data.health.data.version}`
          : null,
      tone:
        data.health.isError || health === "down"
          ? "failed"
          : health === "degraded"
            ? "waiting"
            : health === "up"
              ? "live"
              : "idle",
      description: t(
        "Every request is authenticated, authorized, checked against budgets, and audited before it reaches an engine.",
      ),
    },
    {
      id: "agents",
      column: 2,
      title: t("Agent engine"),
      metric: pick(access.agents, data.running, () =>
        tp(running, "{count} running", "{count} running"),
      ),
      tone: locked(access.agents, running > 0 ? "live" : "idle"),
      description: t(
        "LangGraph agents plan, call tools, and delegate to sub-agents within their limits.",
      ),
      to: paths.executions,
    },
    {
      id: "workflows",
      column: 2,
      title: t("Workflows"),
      metric: pick(access.workflows, data.workflows, (list) =>
        tp(list.length, "{count} workflow", "{count} workflows"),
      ),
      tone: locked(access.workflows, "idle"),
      description: t(
        "Business processes run on Flowable; human tasks wait in the approval center.",
      ),
      to: paths.workflows,
    },
    {
      id: "gateway",
      column: 3,
      title: t("LLM gateway"),
      metric: pick(access.usage, data.usage, (summary) =>
        t("{count} requests", { count: compact(summary.totals.requests) }),
      ),
      tone: locked(access.usage, requests > 0 ? "model" : "idle"),
      description: t(
        "One OpenAI-compatible endpoint routes to every provider with budgets and fallbacks.",
      ),
      to: paths.usage,
    },
    {
      id: "knowledge",
      column: 3,
      title: t("Knowledge"),
      metric: pick(access.knowledge, data.knowledge, (bases) =>
        tp(bases.length, "{count} knowledge base", "{count} knowledge bases"),
      ),
      tone: locked(access.knowledge, "idle"),
      description: t("Hybrid retrieval over your documents, with citations for every answer."),
      to: paths.knowledge,
    },
    {
      id: "tools",
      column: 3,
      title: t("MCP tools"),
      metric: pick(access.tools, data.servers, (servers) =>
        tp(servers.length, "{count} MCP server", "{count} MCP servers"),
      ),
      tone: locked(access.tools, "idle"),
      description: t(
        "Tools are reviewed before use; writes need an approval bound to the exact action.",
      ),
      to: paths.integrations,
    },
    {
      id: "models",
      column: 4,
      title: t("Models"),
      metric: pick(access.models, data.models, () =>
        openCircuits > 0
          ? tp(openCircuits, "{count} provider failing", "{count} providers failing")
          : tp(enabledModels, "{count} model enabled", "{count} models enabled"),
      ),
      tone: locked(
        access.models,
        openCircuits > 0 ? "failed" : enabledModels > 0 ? "model" : "idle",
      ),
      description: t(
        "Local and cloud models behind circuit breakers; failures fall back automatically.",
      ),
      to: paths.models,
    },
    {
      id: "people",
      column: 4,
      title: t("People"),
      metric: pick(data.approvals.enabled, data.approvals, () =>
        pending > 0 ? tp(pending, "{count} waiting", "{count} waiting") : t("Nothing waiting"),
      ),
      tone: locked(data.approvals.enabled, pending > 0 ? "waiting" : "idle"),
      description: t("Risky actions stop here until someone with the right permission decides."),
      to: paths.approvals,
    },
  ];
}

interface Paths {
  apiKeys: string;
  members: string;
  executions?: string;
  workflows?: string;
  usage?: string;
  knowledge?: string;
  integrations?: string;
  models?: string;
  approvals?: string;
}

function trace(selected: NodeId | null) {
  if (!selected) return null;
  const up = new Set<NodeId>();
  const down = new Set<NodeId>();
  const walk = (from: NodeId, set: Set<NodeId>, forward: boolean) => {
    for (const [a, b] of EDGES) {
      const [source, target] = forward ? [a, b] : [b, a];
      if (source === from && !set.has(target)) {
        set.add(target);
        walk(target, set, forward);
      }
    }
  };
  walk(selected, down, true);
  walk(selected, up, false);
  const nodes = new Set<NodeId>([selected, ...up, ...down]);
  const edges = new Set(
    EDGES.filter(
      ([a, b]) =>
        (up.has(a) && (up.has(b) || b === selected)) ||
        ((a === selected || down.has(a)) && down.has(b)),
    ).map(([a, b]) => `${a}-${b}`),
  );
  return { nodes, edges };
}

const HEADER = 30;
const STAGE = 262;
const NODE_H = 74;
const TALL_H = 188;
const V_GAP = 14;
const COMPACT_BELOW = 760;

function layout(nodes: FlowNode[], width: number) {
  const gap = Math.min(72, Math.max(32, width * 0.055));
  const nodeWidth = (width - gap * (COLUMNS.length - 1)) / COLUMNS.length;
  const boxes = new Map<NodeId, { x: number; y: number; w: number; h: number }>();
  COLUMNS.forEach((_, column) => {
    const inColumn = nodes.filter((node) => node.column === column);
    const heights = inColumn.map((node) => (node.id === "control" ? TALL_H : NODE_H));
    const total = heights.reduce((sum, h) => sum + h, 0) + V_GAP * (inColumn.length - 1);
    let y = HEADER + (STAGE - total) / 2;
    inColumn.forEach((node, index) => {
      const h = heights[index] ?? NODE_H;
      boxes.set(node.id, { x: column * (nodeWidth + gap), y, w: nodeWidth, h });
      y += h + V_GAP;
    });
  });
  return { boxes, gap, nodeWidth };
}

function NodeBody({
  node,
  i18n,
  live,
  compact,
}: {
  node: FlowNode;
  i18n: I18n;
  live: boolean;
  compact: boolean;
}) {
  return (
    <>
      <span className="flex items-center gap-2">
        <span className={cn("size-1.5 shrink-0 rounded-full", TONE_DOT[node.tone])} />
        <span className="truncate text-[13px] font-medium text-panel-fg">{node.title}</span>
        {node.tone === "locked" && <LockIcon className="ml-auto size-3 text-panel-fg-2" />}
      </span>
      <span className="mt-1.5 block truncate font-mono text-[11px] text-panel-fg-2">
        {node.metric ?? (
          <span className="inline-block h-2.5 w-16 animate-pulse rounded bg-white/10" />
        )}
      </span>
      {node.id === "control" && (
        <span
          className={cn(
            "mt-3 border-t border-panel-line pt-3",
            compact ? "flex flex-wrap gap-x-3 gap-y-1" : "block space-y-1.5",
          )}
        >
          {GATES.map((gate, index) => (
            <span
              key={gate}
              className={cn(
                "flex items-center gap-2 font-mono text-[11px] text-panel-fg-2",
                live && "nx-check",
              )}
              style={live ? { animationDelay: `${index * 0.45}s` } : undefined}
            >
              <CheckIcon className="size-3" />
              {i18n.t(gate)}
            </span>
          ))}
        </span>
      )}
    </>
  );
}

/**
 * The architecture as a live diagram: each component shows a real figure from its API, colored by
 * state. Paths animate only toward components with activity (running work, model traffic in the
 * last 7 days, or decisions waiting). Select a component to trace what feeds it and what it feeds.
 */
export function PlatformFlow({ data, workspace }: { data: OverviewData; workspace: Workspace }) {
  const i18n = useI18n();
  const { t } = i18n;
  const { orgPath, organization } = useOrg();
  const [selected, setSelected] = useState<NodeId | null>(null);
  const [width, setWidth] = useState(0);
  const stage = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const element = stage.current;
    if (!element) return;
    setWidth(element.clientWidth);
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const ws = (suffix: string) => orgPath(`w/${workspace.slug}/${suffix}`);
  const { access } = data;
  const paths: Paths = {
    apiKeys: orgPath("settings/api-keys"),
    members: orgPath("members"),
    executions: access.agents ? ws("executions") : undefined,
    workflows: access.workflows ? ws("workflows") : undefined,
    usage: access.usage ? orgPath("llm-usage") : undefined,
    knowledge: access.knowledge ? ws("knowledge") : undefined,
    integrations: access.tools ? ws("integrations") : undefined,
    models: access.models ? orgPath("model-providers") : undefined,
    approvals: data.approvals.enabled ? orgPath("approvals") : undefined,
  };
  const nodes = buildNodes(data, organization.member_count, i18n, paths);
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const path = useMemo(() => trace(selected), [selected]);
  const compactLayout = width < COMPACT_BELOW;
  const focus = selected ? byId.get(selected) : undefined;
  const live = byId.get("control")?.tone === "live";

  const nodeButton = (node: FlowNode, style?: React.CSSProperties, index = 0) => (
    <button
      key={node.id}
      type="button"
      aria-pressed={selected === node.id}
      onClick={() => setSelected(selected === node.id ? null : node.id)}
      style={{ ...style, animationDelay: `${120 + index * 60}ms` }}
      className={cn(
        "nx-pop rounded-xl border bg-panel-2 px-3.5 py-3 text-left transition-[opacity,border-color,box-shadow,transform] duration-300 hover:-translate-y-0.5 hover:border-white/25 focus-visible:ring-2 focus-visible:ring-p-iris focus-visible:outline-none",
        TONE_BORDER[node.tone],
        style && "absolute",
        path && !path.nodes.has(node.id) && "opacity-30",
        selected === node.id &&
          "border-white/40 shadow-[0_0_0_1px_rgb(255_255_255/0.15),0_18px_40px_-18px_rgb(0_0_0/0.9)]",
      )}
    >
      <NodeBody node={node} i18n={i18n} live={live} compact={compactLayout} />
    </button>
  );

  let content: React.ReactNode;
  if (compactLayout) {
    content = (
      <div className="space-y-4">
        {COLUMNS.map((column, index) => (
          <div key={column}>
            <p className="mb-2 font-mono text-[10px] tracking-[0.14em] text-panel-fg-2 uppercase">
              {t(column)}
            </p>
            <div className="grid gap-2 @sm:grid-cols-2 @xl:grid-cols-3">
              {nodes
                .filter((node) => node.column === index)
                .map((node, i) => nodeButton(node, undefined, i))}
            </div>
          </div>
        ))}
      </div>
    );
  } else {
    const { boxes, gap, nodeWidth } = layout(nodes, width);
    content = (
      <div className="relative" style={{ height: HEADER + STAGE }}>
        {COLUMNS.map((column, index) => (
          <p
            key={column}
            className="absolute top-0 truncate font-mono text-[10px] tracking-[0.14em] text-panel-fg-2 uppercase"
            style={{ left: index * (nodeWidth + gap), width: nodeWidth }}
          >
            {t(column)}
          </p>
        ))}
        <svg
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          width={width}
          height={HEADER + STAGE}
        >
          {EDGES.map(([from, to], index) => {
            const a = boxes.get(from);
            const b = boxes.get(to);
            const source = byId.get(from);
            const target = byId.get(to);
            if (!a || !b || !source || !target) return null;
            const x1 = a.x + a.w;
            const y1 = a.y + a.h / 2;
            const x2 = b.x;
            const y2 = b.y + b.h / 2;
            const bend = Math.max(14, (x2 - x1) * 0.55);
            const d = `M${x1} ${y1} C${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`;
            const key = `${from}-${to}`;
            const dim = path && !path.edges.has(key);
            const color = TONE_STROKE[target.tone];
            const flowing =
              Boolean(color) && source.tone !== "failed" && source.tone !== "locked" && !dim;
            return (
              <g key={key} className="transition-opacity duration-300" opacity={dim ? 0.15 : 1}>
                <path
                  d={d}
                  fill="none"
                  stroke={target.tone === "failed" ? "var(--p-red)" : "var(--p-edge)"}
                  strokeWidth="1.25"
                  strokeDasharray={
                    target.tone === "failed" || target.tone === "locked" ? "3 4" : undefined
                  }
                  pathLength={100}
                  className="nx-fade"
                />
                {flowing && (
                  <path
                    d={d}
                    fill="none"
                    stroke={color}
                    strokeWidth="2"
                    strokeLinecap="round"
                    pathLength={100}
                    className="nx-comet"
                    style={{ animationDelay: `${(index * 0.37) % 2.6}s` }}
                  />
                )}
              </g>
            );
          })}
        </svg>
        {nodes.map((node, index) => {
          const box = boxes.get(node.id);
          return box
            ? nodeButton(node, { left: box.x, top: box.y, width: box.w, height: box.h }, index)
            : null;
        })}
      </div>
    );
  }

  return (
    <section
      aria-labelledby="platform-flow-title"
      className="relative nx-rise overflow-hidden rounded-2xl bg-panel text-panel-fg shadow-pop ring-1 ring-black/10"
      style={{ animationDelay: "120ms" }}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_80%_at_20%_0%,rgb(46_230_197/0.08),transparent_60%),radial-gradient(50%_70%_at_90%_100%,rgb(124_140_255/0.1),transparent_60%)]"
      />
      <div className="relative flex flex-wrap items-start justify-between gap-4 px-5 pt-5 md:px-6">
        <div className="space-y-1">
          <h2 id="platform-flow-title" className="text-[15px] font-semibold tracking-tight">
            {t("Live platform flow")}
          </h2>
          <p className="max-w-xl text-[13px] text-panel-fg-2">
            {t(
              "Real figures from each component. Select one to trace what feeds it and what it feeds.",
            )}
          </p>
        </div>
        <ul className="flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono text-[10.5px] text-panel-fg-2">
          {(
            [
              ["live", "Live"],
              ["model", "Model traffic"],
              ["waiting", "Waiting on a person"],
              ["failed", "Failing"],
            ] as const
          ).map(([tone, label]) => (
            <li key={tone} className="flex items-center gap-1.5">
              <span className={cn("size-1.5 rounded-full", TONE_DOT[tone])} />
              {t(label)}
            </li>
          ))}
        </ul>
      </div>
      <div className="relative px-5 pt-6 pb-5 md:px-6">
        <div ref={stage} role="group" aria-label={t("Live platform flow")} className="@container">
          {content}
        </div>
      </div>
      <div className="relative flex min-h-12 flex-wrap items-center gap-x-4 gap-y-2 border-t border-panel-line bg-white/[0.02] px-5 py-3 text-[13px] md:px-6">
        {focus ? (
          <>
            <span className="font-medium">{focus.title}</span>
            <span className="min-w-0 flex-1 text-panel-fg-2">{focus.description}</span>
            {focus.to && (
              <Link
                to={focus.to}
                className="inline-flex items-center gap-1 font-medium text-[var(--p-signal-soft)] hover:underline"
              >
                {t("Open")} <ArrowUpRightIcon className="size-3.5" />
              </Link>
            )}
          </>
        ) : (
          <span className="text-panel-fg-2">
            {t(
              "Animated paths lead to components with work running now, model traffic in the last 7 days, or decisions waiting.",
            )}
          </span>
        )}
      </div>
    </section>
  );
}
