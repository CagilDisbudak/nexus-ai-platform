import { useMutation, useQuery } from "@tanstack/react-query";
import {
  LoaderCircleIcon,
  MessageCircleQuestionIcon,
  QuoteIcon,
  SearchIcon,
  SparklesIcon,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { AnswerView } from "@/features/knowledge/answer-view";
import { strategyBlocker } from "@/features/knowledge/retrieval";
import type { KnowledgeContext } from "@/features/knowledge/workspace-gate";
import { useOrg } from "@/features/organizations/org-context";
import { ChatProblem } from "@/features/playground/chat-problem";
import { gatewayApi, gatewayKeys } from "@/lib/api/gateway";
import {
  type AnswerMode,
  knowledgeApi,
  knowledgeKeys,
  type QueryRequest,
  type RetrievalStrategy,
} from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

const AUTO = "__auto__";

export function AskPanel({ workspace, permissions }: KnowledgeContext) {
  const { can, orgPath } = useOrg();
  const canInvoke = permissions.has("model:invoke");
  const canRead = permissions.has("knowledge:read");
  const bases = useQuery({
    queryKey: knowledgeKeys.bases(workspace.id),
    queryFn: () => knowledgeApi.bases(workspace.id),
    enabled: canRead,
  });
  const models = useQuery({
    queryKey: gatewayKeys.invocable(workspace.id),
    queryFn: () => gatewayApi.invocableModels(workspace.id),
    enabled: canInvoke,
  });
  const strategies = useQuery({
    queryKey: knowledgeKeys.strategies(workspace.id),
    queryFn: () => knowledgeApi.strategies(workspace.id),
  });

  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<AnswerMode>(canInvoke ? "generative" : "extractive");
  const [allBases, setAllBases] = useState(true);
  const [selectedBases, setSelectedBases] = useState<string[]>([]);
  const [model, setModel] = useState(AUTO);
  const [topK, setTopK] = useState("5");
  const [threshold, setThreshold] = useState("");
  const [strategy, setStrategy] = useState<RetrievalStrategy>("classic");
  const [rerank, setRerank] = useState(false);
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [asked, setAsked] = useState<string | null>(null);
  const selectedStrategy = strategies.data?.find((item) => item.key === strategy);
  const labelOf = (key: RetrievalStrategy) =>
    strategies.data?.find((item) => item.key === key)?.label ?? key;

  const ask = useMutation({
    mutationFn: (body: QueryRequest) => knowledgeApi.query(body),
  });

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const text = question.trim();
    if (!text || ask.isPending) return;
    const next: Record<string, string[]> = {};
    const k = Number(topK);
    if (!Number.isInteger(k) || k < 1 || k > 20) next.top_k = ["Use 1 to 20."];
    let scoreThreshold: number | null = null;
    if (threshold.trim() !== "") {
      const parsed = Number(threshold);
      if (!Number.isFinite(parsed) || parsed < 0 || parsed > 1)
        next.score_threshold = ["Use a number from 0 to 1."];
      else scoreThreshold = parsed;
    }
    if (!allBases && selectedBases.length === 0)
      next.knowledge_base_ids = ["Choose at least one knowledge base."];
    setErrors(next);
    if (Object.keys(next).length > 0) return;
    setAsked(text);
    const modelCalls = mode === "generative" || selectedStrategy?.uses_model === true;
    ask.mutate({
      workspace_id: workspace.id,
      question: text,
      mode,
      top_k: k,
      ...(allBases ? {} : { knowledge_base_ids: selectedBases }),
      ...(scoreThreshold !== null ? { score_threshold: scoreThreshold } : {}),
      ...(modelCalls && model !== AUTO ? { model } : {}),
      // Defaults (classic, no reranking) are left to the engine.
      ...(strategy !== "classic" ? { strategy } : {}),
      ...(rerank ? { rerank: true } : {}),
    });
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  const noBases = canRead && bases.isSuccess && bases.data.length === 0;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="space-y-4">
        <Card>
          <CardContent className="pt-5">
            <form onSubmit={submit} className="space-y-3">
              <FormField label="Question">
                {(props) => (
                  <Textarea
                    {...props}
                    rows={3}
                    maxLength={2000}
                    placeholder="Ask something your documents answer… (Enter to ask, Shift+Enter for a new line)"
                    value={question}
                    onChange={(event) => setQuestion(event.target.value)}
                    onKeyDown={onKeyDown}
                  />
                )}
              </FormField>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-muted-foreground">
                  {mode === "extractive"
                    ? "Extractive: quotes the most relevant passages; no language model is used."
                    : "Generative: a model answers only from the retrieved passages and cites them."}
                </p>
                <Button type="submit" disabled={!question.trim() || ask.isPending}>
                  {ask.isPending ? <LoaderCircleIcon className="animate-spin" /> : <SearchIcon />}
                  {ask.isPending ? "Searching…" : "Ask"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        {noBases ? (
          <EmptyState
            icon={MessageCircleQuestionIcon}
            title="No knowledge bases in this workspace"
            description="Create a knowledge base and upload documents first; questions are answered only from them."
          />
        ) : ask.isIdle ? (
          <EmptyState
            icon={MessageCircleQuestionIcon}
            title="Ask a question"
            description="Answers cite the document, version, section, and passage they come from. Without supporting passages you get an explicit “not enough evidence” instead of a guess."
          />
        ) : (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-normal text-muted-foreground">
                <span className="sr-only">Question: </span>
                {asked}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {ask.isPending ? (
                <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
                  <LoaderCircleIcon className="size-4 animate-spin" />
                  {mode === "generative" || selectedStrategy?.uses_model
                    ? "Retrieving passages and asking the model…"
                    : "Retrieving passages…"}
                </p>
              ) : ask.isError ? (
                <ChatProblem
                  error={ask.error}
                  classification={workspace.data_classification}
                  budgetsPath={can("usage:read") ? orgPath("llm-usage") : undefined}
                  providersPath={can("model:read") ? orgPath("model-providers") : undefined}
                />
              ) : (
                <AnswerView
                  key={ask.submittedAt}
                  result={ask.data}
                  strategyLabel={labelOf(ask.data.retrieval.strategy)}
                />
              )}
            </CardContent>
          </Card>
        )}
      </div>

      <Card className="h-fit">
        <CardHeader>
          <CardTitle className="text-sm">Answer settings</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-1.5">
            <span className="text-sm font-medium" id="answer-mode-label">
              Answer mode
            </span>
            <div
              role="group"
              aria-labelledby="answer-mode-label"
              className="grid grid-cols-2 rounded-md border p-0.5"
            >
              {(
                [
                  ["generative", "Generative", SparklesIcon],
                  ["extractive", "Extractive", QuoteIcon],
                ] as const
              ).map(([value, label, Icon]) => {
                const disabled = value === "generative" && !canInvoke;
                return (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={mode === value}
                    disabled={disabled}
                    onClick={() => setMode(value)}
                    className={cn(
                      "inline-flex items-center justify-center gap-1.5 rounded-[5px] px-3 py-1 text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50 [&>svg]:size-4",
                      mode === value
                        ? "bg-secondary font-medium text-secondary-foreground"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    <Icon /> {label}
                  </button>
                );
              })}
            </div>
            {!canInvoke && (
              <p className="text-xs text-muted-foreground">
                Generative answers need the model:invoke permission in this workspace.
              </p>
            )}
          </div>

          {(mode === "generative" || selectedStrategy?.uses_model === true) && canInvoke && (
            <FormField
              label="Model"
              hint={models.isError ? "The model catalog could not be loaded." : undefined}
            >
              {(props) => (
                <Select value={model} onValueChange={setModel}>
                  <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={AUTO}>Route automatically</SelectItem>
                    {(models.data ?? []).map((item) => (
                      <SelectItem key={item.alias} value={item.alias}>
                        {item.alias}
                        {item.simulated ? " (simulated)" : ""}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </FormField>
          )}

          {canRead && (
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">Knowledge bases</legend>
              <div className="flex items-center gap-2">
                <Checkbox
                  id="ask-all-bases"
                  checked={allBases}
                  onCheckedChange={(checked) => setAllBases(checked === true)}
                />
                <Label htmlFor="ask-all-bases" className="font-normal">
                  All knowledge bases in this workspace
                </Label>
              </div>
              {!allBases &&
                (bases.data ?? []).map((item) => (
                  <div key={item.id} className="flex items-center gap-2 pl-6">
                    <Checkbox
                      id={`ask-base-${item.id}`}
                      checked={selectedBases.includes(item.id)}
                      onCheckedChange={(checked) =>
                        setSelectedBases((current) =>
                          checked === true
                            ? [...current, item.id]
                            : current.filter((id) => id !== item.id),
                        )
                      }
                    />
                    <Label htmlFor={`ask-base-${item.id}`} className="font-normal">
                      {item.name}
                    </Label>
                  </div>
                ))}
              {errors.knowledge_base_ids && (
                <p className="text-xs text-destructive">{errors.knowledge_base_ids.join(" ")}</p>
              )}
            </fieldset>
          )}

          <FormField
            label="Retrieval strategy"
            hint={
              strategies.isError
                ? "Retrieval strategies could not be loaded; questions use Classic retrieval."
                : selectedStrategy
                  ? (strategyBlocker(selectedStrategy, canInvoke) ?? selectedStrategy.description)
                  : undefined
            }
          >
            {(props) => (
              <Select
                value={strategy}
                onValueChange={(value) => setStrategy(value as RetrievalStrategy)}
                disabled={!strategies.isSuccess}
              >
                <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                  <SelectValue
                    placeholder={strategies.isPending ? "Loading strategies…" : "Classic"}
                  />
                </SelectTrigger>
                <SelectContent>
                  {(strategies.data ?? []).map((item) => {
                    const blocker = strategyBlocker(item, canInvoke);
                    return (
                      <SelectItem key={item.key} value={item.key} disabled={blocker !== null}>
                        {item.label}
                        {item.uses_model ? " · uses a model" : ""}
                        {!item.available ? " · unavailable" : ""}
                      </SelectItem>
                    );
                  })}
                </SelectContent>
              </Select>
            )}
          </FormField>

          <div className="grid gap-1">
            <div className="flex items-center gap-2">
              <Checkbox
                id="ask-rerank"
                checked={rerank || strategy === "rerank"}
                disabled={strategy === "rerank"}
                onCheckedChange={(checked) => setRerank(checked === true)}
              />
              <Label htmlFor="ask-rerank" className="font-normal">
                Rerank passages with the cross-encoder
              </Label>
            </div>
            <p className="pl-6 text-xs text-muted-foreground">
              {strategy === "rerank"
                ? "The Reranking strategy always reranks."
                : "Re-scores the retrieved candidates with a local cross-encoder model."}
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <FormField label="Passages (top-k)" errors={errors.top_k}>
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={topK}
                  onChange={(event) => setTopK(event.target.value)}
                />
              )}
            </FormField>
            <FormField label="Threshold" errors={errors.score_threshold}>
              {(props) => (
                <Input
                  {...props}
                  inputMode="decimal"
                  placeholder="Default"
                  value={threshold}
                  onChange={(event) => setThreshold(event.target.value)}
                />
              )}
            </FormField>
          </div>
          <p className="-mt-2 text-xs text-muted-foreground">
            The threshold (0–1) overrides each knowledge base&apos;s minimum similarity for this
            question.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
