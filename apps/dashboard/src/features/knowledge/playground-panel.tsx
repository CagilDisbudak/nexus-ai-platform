import { useMutation, useQuery } from "@tanstack/react-query";
import { FlaskConicalIcon, LoaderCircleIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { PassageCard } from "@/features/knowledge/passage-card";
import {
  DEFAULT_PLAYGROUND_STRATEGIES,
  PLAYGROUND_STATUS,
  strategyBlocker,
} from "@/features/knowledge/retrieval";
import { StrategySteps } from "@/features/knowledge/strategy-steps";
import type { KnowledgeContext } from "@/features/knowledge/workspace-gate";
import { SimulatedBadge } from "@/features/models/gateway-badges";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import {
  type AnswerMode,
  knowledgeApi,
  knowledgeKeys,
  type PlaygroundRequest,
  type PlaygroundResult,
  type RetrievalStrategy,
} from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

/**
 * RAG Playground (EVAL-001): one question, several retrieval strategies, results side by side. Every number
 * shown comes from the knowledge engine's response; nothing is computed here beyond formatting.
 */
export function PlaygroundPanel({ workspace, permissions }: KnowledgeContext) {
  const canInvoke = permissions.has("model:invoke");
  const canRead = permissions.has("knowledge:read");
  const bases = useQuery({
    queryKey: knowledgeKeys.bases(workspace.id),
    queryFn: () => knowledgeApi.bases(workspace.id),
    enabled: canRead,
  });
  const strategies = useQuery({
    queryKey: knowledgeKeys.strategies(workspace.id),
    queryFn: () => knowledgeApi.strategies(workspace.id),
  });
  const [question, setQuestion] = useState("");
  const [selected, setSelected] = useState<RetrievalStrategy[]>([...DEFAULT_PLAYGROUND_STRATEGIES]);
  const [selectedBases, setSelectedBases] = useState<string[] | null>(null);
  const [mode, setMode] = useState<AnswerMode>("extractive");
  const [topK, setTopK] = useState("5");
  const [threshold, setThreshold] = useState("");
  const [rerank, setRerank] = useState(false);
  const [model, setModel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const compare = useMutation({
    mutationFn: (body: PlaygroundRequest) => knowledgeApi.playground(body),
  });

  function toggle(key: RetrievalStrategy, on: boolean) {
    setSelected((current) =>
      on
        ? [...current.filter((item) => item !== key), key]
        : current.filter((item) => item !== key),
    );
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    const k = Number(topK);
    const scoreThreshold = threshold.trim() === "" ? null : Number(threshold);
    if (!text) return setError("Enter a question.");
    if (selected.length === 0) return setError("Choose at least one strategy.");
    if (!Number.isInteger(k) || k < 1 || k > 20) return setError("Top K must be 1 to 20.");
    if (scoreThreshold !== null && !(scoreThreshold >= 0 && scoreThreshold <= 1))
      return setError("The similarity threshold must be a number from 0 to 1.");
    if (selectedBases !== null && selectedBases.length === 0)
      return setError("Choose at least one knowledge base.");
    setError(null);
    compare.mutate({
      workspace_id: workspace.id,
      question: text,
      strategies: selected,
      mode,
      top_k: k,
      rerank,
      ...(scoreThreshold !== null ? { score_threshold: scoreThreshold } : {}),
      ...(selectedBases !== null ? { knowledge_base_ids: selectedBases } : {}),
      ...(model.trim() ? { model: model.trim() } : {}),
    });
  }

  if (strategies.isError)
    return <ErrorState error={strategies.error} onRetry={() => void strategies.refetch()} />;
  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="pt-5">
          <form onSubmit={submit} className="space-y-4" aria-label="Compare retrieval strategies">
            <FormField label="Question">
              {(props) => (
                <Textarea
                  {...props}
                  rows={2}
                  maxLength={2000}
                  placeholder="Ask one question; every selected strategy answers it."
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                />
              )}
            </FormField>
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Strategies</legend>
              {strategies.isPending ? (
                <Skeleton className="h-24" />
              ) : (
                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  {strategies.data.map((info) => {
                    const blocker = strategyBlocker(info, canInvoke);
                    const id = `strategy-${info.key}`;
                    return (
                      <div
                        key={info.key}
                        className={cn("rounded-md border p-2.5 text-sm", blocker && "opacity-60")}
                        title={blocker ?? info.description}
                      >
                        <div className="flex items-center gap-2">
                          <Checkbox
                            id={id}
                            checked={selected.includes(info.key)}
                            disabled={blocker !== null}
                            onCheckedChange={(value) => toggle(info.key, value === true)}
                          />
                          <Label htmlFor={id} className="font-medium">
                            {info.label}
                          </Label>
                          {info.uses_model && (
                            <Badge variant="secondary" className="ml-auto text-[10px]">
                              uses a model
                            </Badge>
                          )}
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {blocker ?? info.description}
                        </p>
                      </div>
                    );
                  })}
                </div>
              )}
            </fieldset>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <FormField label="Answer">
                {(props) => (
                  <select
                    {...props}
                    className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                    value={mode}
                    onChange={(event) => setMode(event.target.value as AnswerMode)}
                  >
                    <option value="extractive">Extractive (no model)</option>
                    <option value="generative" disabled={!canInvoke}>
                      Generative
                    </option>
                  </select>
                )}
              </FormField>
              <FormField label="Top K">
                {(props) => (
                  <Input
                    {...props}
                    inputMode="numeric"
                    value={topK}
                    onChange={(e) => setTopK(e.target.value)}
                  />
                )}
              </FormField>
              <FormField label="Similarity threshold">
                {(props) => (
                  <Input
                    {...props}
                    placeholder="Knowledge base default"
                    value={threshold}
                    onChange={(event) => setThreshold(event.target.value)}
                  />
                )}
              </FormField>
              <FormField label="Model alias">
                {(props) => (
                  <Input
                    {...props}
                    placeholder="Automatic routing"
                    disabled={!canInvoke}
                    value={model}
                    onChange={(event) => setModel(event.target.value)}
                  />
                )}
              </FormField>
              <div className="flex items-end gap-2 pb-2">
                <Checkbox
                  id="playground-rerank"
                  checked={rerank}
                  onCheckedChange={(v) => setRerank(v === true)}
                />
                <Label htmlFor="playground-rerank">Rerank every strategy</Label>
              </div>
            </div>
            {canRead && bases.isSuccess && bases.data.length > 0 && (
              <fieldset className="flex flex-wrap items-center gap-3 text-sm">
                <legend className="sr-only">Knowledge bases</legend>
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="playground-all-bases"
                    checked={selectedBases === null}
                    onCheckedChange={(value) => setSelectedBases(value === true ? null : [])}
                  />
                  <Label htmlFor="playground-all-bases">All knowledge bases</Label>
                </div>
                {selectedBases !== null &&
                  bases.data.map((kb) => (
                    <div key={kb.id} className="flex items-center gap-2">
                      <Checkbox
                        id={`playground-kb-${kb.id}`}
                        checked={selectedBases.includes(kb.id)}
                        onCheckedChange={(value) =>
                          setSelectedBases((current) =>
                            value === true
                              ? [...(current ?? []), kb.id]
                              : (current ?? []).filter((id) => id !== kb.id),
                          )
                        }
                      />
                      <Label htmlFor={`playground-kb-${kb.id}`}>{kb.name}</Label>
                    </div>
                  ))}
              </fieldset>
            )}
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <Button type="submit" disabled={compare.isPending}>
              {compare.isPending ? (
                <LoaderCircleIcon className="animate-spin" />
              ) : (
                <FlaskConicalIcon />
              )}
              Compare {selected.length} {selected.length === 1 ? "strategy" : "strategies"}
            </Button>
          </form>
        </CardContent>
      </Card>

      {compare.isError && <ErrorState error={compare.error} onRetry={() => compare.reset()} />}
      {compare.isPending && <Skeleton className="h-48" />}
      {compare.isIdle && (
        <EmptyState
          icon={FlaskConicalIcon}
          title="Compare retrieval strategies"
          description="Pick strategies, ask a question, and see each strategy's passages, answer, citations, latency, tokens, and cost side by side."
        />
      )}
      {compare.isSuccess && (
        <section aria-label="Comparison" className="space-y-4">
          {compare.data.embedding_simulated && (
            <p className="text-xs text-muted-foreground">
              Retrieval used the deterministic test embedder, which matches wording, not meaning.
            </p>
          )}
          <ComparisonTable results={compare.data.results} />
          <div className="flex gap-4 overflow-x-auto pb-2">
            {compare.data.results.map((result) => (
              <StrategyColumn key={result.strategy} result={result} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function ComparisonTable({ results }: { results: PlaygroundResult[] }) {
  return (
    <Card>
      <CardContent className="overflow-x-auto pt-4">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted-foreground">
            <tr>
              <th className="py-1 pr-4 font-medium">Strategy</th>
              <th className="py-1 pr-4 font-medium">Status</th>
              <th className="py-1 pr-4 text-right font-medium">Passages</th>
              <th className="py-1 pr-4 text-right font-medium">Retrieval</th>
              <th className="py-1 pr-4 text-right font-medium">Total</th>
              <th className="py-1 pr-4 text-right font-medium">Model calls</th>
              <th className="py-1 pr-4 text-right font-medium">Tokens</th>
              <th className="py-1 text-right font-medium">Cost</th>
            </tr>
          </thead>
          <tbody>
            {results.map((result) => (
              <tr
                key={result.strategy}
                className="border-t"
                data-testid={`comparison-${result.strategy}`}
              >
                <td className="py-1.5 pr-4 font-medium">{result.label}</td>
                <td className="py-1.5 pr-4">
                  <Badge variant={PLAYGROUND_STATUS[result.status].variant}>
                    {PLAYGROUND_STATUS[result.status].label}
                  </Badge>
                </td>
                <td className="py-1.5 pr-4 text-right tabular-nums">{result.sources.length}</td>
                <td className="py-1.5 pr-4 text-right tabular-nums">
                  {formatMs(result.retrieval_latency_ms)}
                </td>
                <td className="py-1.5 pr-4 text-right tabular-nums">
                  {formatMs(result.latency_ms)}
                </td>
                <td className="py-1.5 pr-4 text-right tabular-nums">{result.usage.model_calls}</td>
                <td className="py-1.5 pr-4 text-right tabular-nums">
                  {formatTokens(result.usage.prompt_tokens + result.usage.completion_tokens)}
                </td>
                <td className="py-1.5 text-right tabular-nums">
                  {formatUsd(result.usage.cost_usd)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

function StrategyColumn({ result }: { result: PlaygroundResult }) {
  const status = PLAYGROUND_STATUS[result.status];
  return (
    <Card className="w-[22rem] shrink-0" data-testid={`strategy-${result.strategy}`}>
      <CardHeader className="pb-2">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          {result.label}
          <Badge variant={status.variant}>{status.label}</Badge>
          {(result.usage.simulated || result.model?.simulated) && <SimulatedBadge />}
        </CardTitle>
        <p className="text-xs text-muted-foreground">
          {formatMs(result.latency_ms)} total · {formatMs(result.retrieval_latency_ms)} retrieval ·{" "}
          {formatTokens(result.usage.prompt_tokens + result.usage.completion_tokens)} tokens ·{" "}
          {formatUsd(result.usage.cost_usd)}
          {result.model && ` · ${result.model.alias}`}
        </p>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {result.error && (
          <p className="rounded-md bg-muted p-2 text-xs" role="note">
            {result.error.detail}
          </p>
        )}
        {result.answer && <p className="whitespace-pre-wrap">{result.answer}</p>}
        {result.warnings.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-4 text-xs text-muted-foreground">
            {result.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        )}
        {result.steps.length > 0 && <StrategySteps steps={result.steps} />}
        {result.sources.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
              Passages ({result.sources.length})
            </p>
            {result.sources.map((source) => (
              <PassageCard
                key={source.chunk_id}
                citation={source}
                showScores
                preview={220}
                highlighted={result.citations.some((cited) => cited.chunk_id === source.chunk_id)}
              />
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
