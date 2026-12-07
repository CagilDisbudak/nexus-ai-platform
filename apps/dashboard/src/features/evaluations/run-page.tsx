import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, DownloadIcon, RotateCcwIcon, SquareIcon, XIcon } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  DETERMINISTIC_LABELS,
  formatMetric,
  JUDGE_LABELS,
  RUN_STATUS,
} from "@/features/evaluations/labels";
import { type KnowledgeContext, KnowledgeWorkspaceGate } from "@/features/knowledge/workspace-gate";
import { SimulatedBadge } from "@/features/models/gateway-badges";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import { useOrg } from "@/features/organizations/org-context";
import {
  DETERMINISTIC_METRICS,
  type EvaluationResult,
  type EvaluationRun,
  evaluationKeys,
  evaluationsApi,
  JUDGE_METRICS,
} from "@/lib/api/evaluations";
import { toastError } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function EvaluationRunPage() {
  return (
    <KnowledgeWorkspaceGate suffix="evaluations" title="Evaluation run">
      {(context) => <RunView {...context} />}
    </KnowledgeWorkspaceGate>
  );
}

function RunView({ workspace, permissions }: KnowledgeContext) {
  const { runId = "" } = useParams();
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const run = useQuery({
    queryKey: evaluationKeys.run(runId),
    queryFn: () => evaluationsApi.run(runId),
    refetchInterval: (query) =>
      query.state.data?.status === "queued" || query.state.data?.status === "running"
        ? 2000
        : false,
  });
  const action = useMutation({
    mutationFn: (kind: "cancel" | "resume") =>
      kind === "cancel" ? evaluationsApi.cancel(runId) : evaluationsApi.resume(runId),
    onSuccess: (updated) => queryClient.setQueryData(evaluationKeys.run(runId), updated),
    onError: (error) => toastError(error),
  });
  const exporting = useMutation({
    mutationFn: (format: "json" | "csv") => evaluationsApi.download(runId, format),
    onError: (error) => toastError(error),
  });

  if (run.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (run.isError) return <ErrorState error={run.error} onRetry={() => void run.refetch()} />;
  const data = run.data;
  const status = RUN_STATUS[data.status];
  const canManage = permissions.has("evaluation:manage");
  const active = data.status === "queued" || data.status === "running";
  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={orgPath(`w/${workspace.slug}/evaluations`)} className="hover:underline">
            Evaluations · {data.dataset_name}
          </Link>
        }
        title={data.name}
        description={`${data.strategies.length} strategies · K = ${data.config.top_k} · ${
          data.config.mode === "extractive" ? "extractive answers" : "generative answers"
        }${data.config.judge_model ? ` · judge ${data.config.judge_model}` : ""}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Badge variant={status.variant}>{status.label}</Badge>
            {canManage && active && (
              <Button size="sm" variant="outline" onClick={() => action.mutate("cancel")}>
                <SquareIcon /> Cancel
              </Button>
            )}
            {canManage && (data.status === "failed" || data.status === "cancelled") && (
              <Button size="sm" variant="outline" onClick={() => action.mutate("resume")}>
                <RotateCcwIcon /> Resume
              </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => exporting.mutate("json")}>
              <DownloadIcon /> JSON
            </Button>
            <Button size="sm" variant="outline" onClick={() => exporting.mutate("csv")}>
              <DownloadIcon /> CSV
            </Button>
          </div>
        }
      />
      <div className="space-y-4">
        <Progress run={data} />
        {data.error && (
          <p role="alert" className="rounded-md border border-destructive/40 p-3 text-sm">
            {data.error.detail} ({data.error.code})
          </p>
        )}
        {data.warnings.map((warning) => (
          <p key={warning} className="text-sm text-muted-foreground">
            {warning}
          </p>
        ))}
        {data.config.embedding_simulated && (
          <p className="text-xs text-muted-foreground">
            This run used the deterministic test embedder, which matches wording, not meaning.
          </p>
        )}
        {data.summary ? (
          <Summary run={data} />
        ) : (
          <EmptyState
            icon={RotateCcwIcon}
            title="The summary appears when the run finishes"
            description="Results below update while the run works."
          />
        )}
        <Results run={data} />
      </div>
    </>
  );
}

function Progress({ run }: { run: EvaluationRun }) {
  return (
    <div className="space-y-1" aria-label="Progress">
      <div className="h-2 overflow-hidden rounded bg-muted">
        <div
          className="h-full bg-primary transition-all"
          style={{ width: `${run.progress.percent}%` }}
        />
      </div>
      <p className="text-xs text-muted-foreground tabular-nums">
        {run.progress.completed} results, {run.progress.failed} errors of {run.progress.total} (
        {run.progress.percent}%)
      </p>
    </div>
  );
}

function Summary({ run }: { run: EvaluationRun }) {
  const strategies = run.summary?.strategies ?? [];
  const judged = strategies.filter((entry) => entry.judge !== null);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Summary by strategy</CardTitle>
        <CardDescription>
          Deterministic metrics are means over items with labels (the count is shown on hover). K ={" "}
          {run.config.top_k}.
        </CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <table className="w-full text-sm" aria-label="Strategy summary">
          <thead className="text-left text-xs text-muted-foreground">
            <tr>
              <th className="py-1 pr-3 font-medium">Strategy</th>
              {DETERMINISTIC_METRICS.map((key) => (
                <th
                  key={key}
                  className="py-1 pr-3 text-right font-medium"
                  title={DETERMINISTIC_LABELS[key].help}
                >
                  {DETERMINISTIC_LABELS[key].label}
                </th>
              ))}
              <th className="py-1 pr-3 text-right font-medium">p50 / p95</th>
              <th className="py-1 pr-3 text-right font-medium">Tokens</th>
              <th className="py-1 pr-3 text-right font-medium">Cost</th>
              <th className="py-1 text-right font-medium">Errors</th>
            </tr>
          </thead>
          <tbody>
            {strategies.map((entry) => (
              <tr
                key={entry.strategy}
                className="border-t"
                data-testid={`summary-${entry.strategy}`}
              >
                <td className="py-1.5 pr-3 font-medium">{entry.label}</td>
                {DETERMINISTIC_METRICS.map((key) => (
                  <td
                    key={key}
                    className="py-1.5 pr-3 text-right tabular-nums"
                    title={`${entry.metrics[key].defined} items with labels`}
                  >
                    {formatMetric(entry.metrics[key].mean)}
                  </td>
                ))}
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {formatMs(entry.latency_ms.p50)} / {formatMs(entry.latency_ms.p95)}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {formatTokens(entry.total_tokens)}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatUsd(entry.cost_usd)}</td>
                <td
                  className="py-1.5 text-right tabular-nums"
                  title={JSON.stringify(entry.error_codes)}
                >
                  {entry.errors}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {judged.length > 0 && (
          <div className="mt-4 space-y-2">
            <p className="text-sm font-medium">
              LLM-as-a-judge{" "}
              <span className="font-normal text-muted-foreground">
                — model opinions, not deterministic measurements
              </span>
            </p>
            <table className="w-full text-sm" aria-label="LLM-as-a-judge summary">
              <thead className="text-left text-xs text-muted-foreground">
                <tr>
                  <th className="py-1 pr-3 font-medium">Strategy</th>
                  {JUDGE_METRICS.map((key) => (
                    <th
                      key={key}
                      className="py-1 pr-3 text-right font-medium"
                      title={JUDGE_LABELS[key].help}
                    >
                      {JUDGE_LABELS[key].label}
                    </th>
                  ))}
                  <th className="py-1 text-right font-medium">Judge</th>
                </tr>
              </thead>
              <tbody>
                {judged.map((entry) => (
                  <tr key={entry.strategy} className="border-t">
                    <td className="py-1.5 pr-3 font-medium">{entry.label}</td>
                    {JUDGE_METRICS.map((key) => (
                      <td key={key} className="py-1.5 pr-3 text-right tabular-nums">
                        {formatMetric(entry.judge?.metrics[key].mean)}
                      </td>
                    ))}
                    <td className="py-1.5 text-right">
                      {entry.judge?.models.join(", ")}{" "}
                      {entry.judge?.simulated && <SimulatedBadge />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Results({ run }: { run: EvaluationRun }) {
  const [strategy, setStrategy] = useState<string>(run.strategies[0] ?? "");
  const [open, setOpen] = useState<string | null>(null);
  const results = useQuery({
    queryKey: evaluationKeys.results(run.id, strategy),
    queryFn: () => evaluationsApi.results(run.id, strategy),
    refetchInterval: run.status === "queued" || run.status === "running" ? 3000 : false,
  });
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center gap-3">
        <CardTitle className="text-base">Results</CardTitle>
        <div
          role="tablist"
          aria-label="Strategy"
          className="inline-flex flex-wrap rounded-md border p-0.5"
        >
          {run.strategies.map((key) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={strategy === key}
              onClick={() => setStrategy(key)}
              className={cn(
                "rounded-[5px] px-2.5 py-0.5 text-sm",
                strategy === key ? "bg-secondary font-medium" : "text-muted-foreground",
              )}
            >
              {run.summary?.strategies.find((entry) => entry.strategy === key)?.label ?? key}
            </button>
          ))}
        </div>
      </CardHeader>
      <CardContent>
        {results.isPending ? (
          <Skeleton className="h-40" />
        ) : results.isError ? (
          <ErrorState error={results.error} onRetry={() => void results.refetch()} />
        ) : results.data.results.length === 0 ? (
          <p className="text-sm text-muted-foreground">No results for this strategy yet.</p>
        ) : (
          <ul className="divide-y text-sm" aria-label="Results">
            {results.data.results.map((result) => (
              <ResultRow
                key={result.id}
                result={result}
                open={open === result.id}
                onToggle={() => setOpen(open === result.id ? null : result.id)}
              />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function ResultRow({
  result,
  open,
  onToggle,
}: {
  result: EvaluationResult;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <li className="py-2">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-start gap-3 text-left"
      >
        <span className="w-8 shrink-0 text-muted-foreground tabular-nums">{result.position}</span>
        <span className="min-w-0 flex-1">{result.question}</span>
        {result.status === "error" ? (
          <Badge variant="destructive">{result.error?.code}</Badge>
        ) : (
          <span className="shrink-0 text-muted-foreground tabular-nums">
            R@K {formatMetric(result.metrics.recall_at_k)} · NDCG{" "}
            {formatMetric(result.metrics.ndcg_at_k)} · {formatMs(result.latency_ms)}
          </span>
        )}
      </button>
      {open && (
        <div className="mt-2 space-y-2 pl-11">
          {result.error && <p className="text-destructive">{result.error.detail}</p>}
          {result.answer && (
            <p className="rounded-md bg-muted p-2 whitespace-pre-wrap">
              {result.answer}
              {result.usage_simulated && <SimulatedBadge />}
            </p>
          )}
          {result.expected.relevant_documents.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Relevant documents: {result.expected.relevant_documents.join(", ")}
            </p>
          )}
          <ol className="space-y-1">
            {result.ranked.map((passage) => (
              <li key={passage.chunk_id} className="flex items-center gap-2 text-xs">
                {passage.relevant ? (
                  <CheckIcon className="size-3.5 text-success" aria-label="relevant" />
                ) : (
                  <XIcon className="size-3.5 text-muted-foreground" aria-label="not relevant" />
                )}
                <span className="font-medium">
                  {passage.rank}. {passage.filename}
                </span>
                {passage.section && (
                  <span className="text-muted-foreground">{passage.section}</span>
                )}
                <span className="ml-auto text-muted-foreground tabular-nums">
                  {passage.score.toFixed(4)}
                </span>
              </li>
            ))}
          </ol>
          {result.judge && (
            <p className="text-xs text-muted-foreground">
              LLM-as-a-judge ({result.judge.model ?? result.judge.requested_model}):{" "}
              {JUDGE_METRICS.map(
                (key) => `${JUDGE_LABELS[key].label} ${formatMetric(result.judge?.metrics[key])}`,
              ).join(" · ")}
              {result.judge.simulated && <SimulatedBadge />}
            </p>
          )}
        </div>
      )}
    </li>
  );
}
