import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BotIcon,
  BoxesIcon,
  BrainIcon,
  EraserIcon,
  LoaderCircleIcon,
  MessageSquareTextIcon,
  SendIcon,
  ShieldAlertIcon,
  SquareIcon,
  UserIcon,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Link, Navigate, useParams } from "react-router";

import { ClassificationBadge } from "@/components/common/badges";
import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { CostBasisBadge, LocalityBadge, SimulatedBadge } from "@/features/models/gateway-badges";
import {
  formatPricing,
  formatTokens,
  REASONING_LABELS,
  STRATEGY_LABELS,
} from "@/features/models/labels";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import { useOrg } from "@/features/organizations/org-context";
import { ChatProblem } from "@/features/playground/chat-problem";
import {
  consumeChatStream,
  newRun,
  type RunInfo,
  runFromCompletion,
  usageFromStream,
} from "@/features/playground/chat-run";
import { RunDetails } from "@/features/playground/run-details";
import {
  type ChatMessage,
  type ChatRequestBody,
  gatewayApi,
  gatewayKeys,
  type InvocableModel,
  type ReasoningEffort,
  type RoutingStrategy,
} from "@/lib/api/gateway";
import type { Workspace } from "@/lib/api/types";

const AUTO = "__auto__";
const MAX_FALLBACKS = 5;

interface Turn {
  id: number;
  role: "user" | "assistant";
  content: string;
  run?: RunInfo;
}

interface ProblemLinks {
  classification: Workspace["data_classification"];
  budgetsPath?: string;
  providersPath?: string;
}

function AssistantMessage({ turn, links }: { turn: Turn; links: ProblemLinks }) {
  const run = turn.run ?? newRun(false);
  return (
    <article aria-label="Assistant response" className="space-y-2">
      <header className="flex flex-wrap items-center gap-2 text-xs">
        <span className="flex size-6 items-center justify-center rounded-md bg-primary/10">
          <BotIcon className="size-3.5 text-primary" />
        </span>
        <span className="font-mono font-medium">{run.model ?? "Gateway"}</span>
        {run.providerName && <span className="text-muted-foreground">via {run.providerName}</span>}
        {run.simulated && <SimulatedBadge prominent />}
      </header>
      {run.problem !== undefined ? (
        <ChatProblem
          error={run.problem}
          classification={links.classification}
          budgetsPath={links.budgetsPath}
          providersPath={links.providersPath}
        />
      ) : (
        (turn.content || run.status === "streaming") && (
          <div
            className="text-sm leading-relaxed break-words whitespace-pre-wrap"
            data-testid="assistant-content"
          >
            {turn.content}
            {run.status === "streaming" && (
              <span
                aria-hidden
                className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-foreground/50 align-text-bottom"
              />
            )}
          </div>
        )
      )}
      {run.status === "connecting" && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground" role="status">
          <LoaderCircleIcon className="size-3.5 animate-spin" />
          {run.streamed ? "Routing the request…" : "Waiting for the complete response…"}
        </p>
      )}
      {run.status === "reasoning" && !turn.content && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground" role="status">
          <BrainIcon className="size-3.5 animate-pulse text-primary" />
          Reasoning… the model is thinking before it answers (its reasoning is never shown).
        </p>
      )}
      {run.problem === undefined && <RunDetails run={run} />}
    </article>
  );
}

function ModelSummary({ model }: { model: InvocableModel }) {
  return (
    <div className="space-y-1.5 text-xs">
      <div className="flex flex-wrap gap-1.5">
        {model.simulated && <SimulatedBadge prominent />}
        <LocalityBadge local={model.is_local} />
      </div>
      <p className="text-muted-foreground">
        {model.provider_name} · {formatTokens(model.context_window)} context
      </p>
      <p className="flex flex-wrap items-center gap-1.5 text-muted-foreground">
        {formatPricing(model.input_cost_per_million, model.output_cost_per_million)}
        <CostBasisBadge basis={model.cost_basis} />
      </p>
    </div>
  );
}

function Playground({ workspace }: { workspace: Workspace }) {
  const queryClient = useQueryClient();
  const { organization, can, orgPath } = useOrg();
  const models = useQuery({
    queryKey: gatewayKeys.invocable(workspace.id),
    queryFn: () => gatewayApi.invocableModels(workspace.id),
  });

  const [selection, setSelection] = useState(AUTO);
  const [fallbacks, setFallbacks] = useState<string[]>([]);
  const [strategy, setStrategy] = useState<RoutingStrategy>("priority");
  const [localOnly, setLocalOnly] = useState(false);
  const [approvedOnly, setApprovedOnly] = useState(false);
  const [reasoning, setReasoning] = useState<ReasoningEffort | "default">("default");
  const [temperature, setTemperature] = useState("");
  const [maxTokens, setMaxTokens] = useState("1024");
  const [streaming, setStreaming] = useState(true);
  const [systemPrompt, setSystemPrompt] = useState("");
  const [settingsErrors, setSettingsErrors] = useState<Record<string, string[]>>({});
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [running, setRunning] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);
  const nextId = useRef(0);
  const logRef = useRef<HTMLDivElement>(null);

  // Abort an in-flight request when leaving the page.
  useEffect(() => () => controllerRef.current?.abort(), []);
  useEffect(() => {
    const log = logRef.current;
    if (log) log.scrollTop = log.scrollHeight;
  }, [turns]);

  const available = models.data ?? [];
  const unapproved = available.filter((model) => !model.approved);
  const selected = available.find((model) => model.alias === selection);
  const auto = selected === undefined;
  const activeFallbacks = auto
    ? []
    : fallbacks.filter(
        (alias) => alias !== selected.alias && available.some((model) => model.alias === alias),
      );
  const streamingSupported = selected ? selected.supports_streaming : true;
  const links: ProblemLinks = {
    classification: workspace.data_classification,
    budgetsPath: can("usage:read") ? orgPath("llm-usage") : undefined,
    providersPath: can("model:read") ? orgPath("model-providers") : undefined,
  };

  const patchTurn = (id: number, update: (turn: Turn) => Turn) =>
    setTurns((current) => current.map((turn) => (turn.id === id ? update(turn) : turn)));
  const patchRun = (id: number, patch: Partial<RunInfo>) =>
    patchTurn(id, (turn) => ({ ...turn, run: { ...(turn.run ?? newRun(true)), ...patch } }));

  function validateSettings(): number | null {
    const errors: Record<string, string[]> = {};
    const tokens = Number(maxTokens);
    if (!Number.isInteger(tokens) || tokens < 1 || tokens > 131_072)
      errors.max_tokens = ["Use a whole number from 1 to 131072."];
    if (temperature.trim() !== "") {
      const value = Number(temperature);
      if (!Number.isFinite(value) || value < 0 || value > 2) errors.temperature = ["Use 0 to 2."];
    }
    setSettingsErrors(errors);
    return Object.keys(errors).length === 0 ? tokens : null;
  }

  async function send(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || running) return;
    const tokens = validateSettings();
    if (tokens === null) return;

    const stream = streaming && streamingSupported;
    const userTurn: Turn = { id: ++nextId.current, role: "user", content: text };
    const id = ++nextId.current;
    const history = [...turns, userTurn];
    const messages: ChatMessage[] = [
      ...(systemPrompt.trim() ? [{ role: "system" as const, content: systemPrompt.trim() }] : []),
      ...history
        .filter((turn) => turn.content.trim() !== "")
        .map((turn) => ({ role: turn.role, content: turn.content })),
    ];
    const body: ChatRequestBody = {
      workspace_id: workspace.id,
      ...(auto
        ? { routing: { strategy, local_only: localOnly, approved_only: approvedOnly } }
        : { model: selected.alias, fallbacks: activeFallbacks }),
      messages,
      max_tokens: tokens,
      ...(temperature.trim() !== "" ? { temperature: Number(temperature) } : {}),
      ...(reasoning !== "default" ? { reasoning_effort: reasoning } : {}),
      stream,
    };
    setDraft("");
    setTurns([...history, { id, role: "assistant", content: "", run: newRun(stream) }]);
    const controller = new AbortController();
    controllerRef.current = controller;
    setRunning(true);
    try {
      if (stream) {
        const response = await gatewayApi.stream(body, controller.signal);
        if (!response.body) throw new Error("The gateway returned an empty response.");
        let gotUsage = false;
        let failed = false;
        await consumeChatStream(response.body, controller.signal, {
          onRoute: (route) =>
            patchRun(id, {
              status: "streaming",
              requestId: route.request_id,
              model: route.model,
              providerName: route.provider_name,
              providerKind: route.provider_kind,
              simulated: route.simulated,
              fallbackFrom: route.fallback_from,
              route: route.route,
            }),
          onReasoning: () =>
            patchTurn(id, (turn) =>
              turn.content
                ? turn
                : { ...turn, run: { ...(turn.run ?? newRun(true)), status: "reasoning" } },
            ),
          onDelta: (delta) =>
            patchTurn(id, (turn) => ({
              ...turn,
              content: turn.content + delta,
              run: { ...(turn.run ?? newRun(true)), status: "streaming" },
            })),
          onFinish: (finishReason) => patchRun(id, { finishReason }),
          onUsage: (usage) => {
            gotUsage = true;
            patchRun(id, {
              requestId: usage.request_id,
              usage: usageFromStream(usage),
              cost: usage.cost,
              latencyMs: usage.latency_ms,
              ttftMs: usage.time_to_first_token_ms,
              warnings: usage.warnings ?? [],
            });
          },
          onError: (streamError) => {
            failed = true;
            patchRun(id, { streamError });
          },
        });
        if (controller.signal.aborted) patchRun(id, { status: "stopped" });
        else if (failed) patchRun(id, { status: "error" });
        else if (!gotUsage)
          patchRun(id, {
            status: "error",
            streamError: {
              code: "incomplete_stream",
              detail: "The stream ended before the gateway reported usage.",
            },
          });
        else patchRun(id, { status: "done" });
      } else {
        const completion = await gatewayApi.complete(body, controller.signal);
        const result = runFromCompletion(completion);
        patchTurn(id, (turn) => ({ ...turn, content: result.content, run: result.run }));
      }
    } catch (error) {
      if (controller.signal.aborted) patchRun(id, { status: "stopped" });
      else patchRun(id, { status: "error", problem: error });
    } finally {
      controllerRef.current = null;
      setRunning(false);
      void queryClient.invalidateQueries({ queryKey: gatewayKeys.usageRoot(organization.id) });
      void queryClient.invalidateQueries({ queryKey: gatewayKeys.budgets(organization.id) });
      // Retries and failures move circuit breakers; provider cards must not show stale state.
      void queryClient.invalidateQueries({ queryKey: gatewayKeys.providers(organization.id) });
    }
  }

  function onComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  }

  function toggleFallback(alias: string, checked: boolean) {
    setFallbacks((current) =>
      checked
        ? [...current.filter((item) => item !== alias), alias]
        : current.filter((item) => item !== alias),
    );
  }

  const noModels = models.isSuccess && available.length === 0;

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Playground"
        description="Send test requests through the NexusAI gateway. Requests use the workspace's permissions, data classification, and budgets, and appear in LLM usage."
        actions={
          <>
            <ClassificationBadge value={workspace.data_classification} />
            <Button
              variant="outline"
              size="sm"
              disabled={turns.length === 0 || running}
              onClick={() => setTurns([])}
            >
              <EraserIcon /> Clear conversation
            </Button>
          </>
        }
      />

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Card className="flex min-h-[28rem] flex-col overflow-hidden">
          <div
            ref={logRef}
            role="log"
            aria-label="Conversation"
            aria-live="polite"
            aria-busy={running}
            className="max-h-[calc(100svh-19rem)] min-h-72 flex-1 space-y-6 overflow-y-auto p-5"
          >
            {turns.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center gap-2 py-10 text-center">
                <MessageSquareTextIcon className="size-6 text-muted-foreground" />
                <p className="font-medium">Start a conversation</p>
                <p className="max-w-sm text-sm text-muted-foreground">
                  Try routing strategies, fallbacks, and streaming. Every response shows the model
                  used, the route taken, token usage, cost, and latency.
                </p>
              </div>
            ) : (
              turns.map((turn) =>
                turn.role === "user" ? (
                  <article key={turn.id} aria-label="Your message" className="flex gap-2">
                    <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-muted">
                      <UserIcon className="size-3.5 text-muted-foreground" />
                    </span>
                    <p className="min-w-0 pt-0.5 text-sm break-words whitespace-pre-wrap">
                      {turn.content}
                    </p>
                  </article>
                ) : (
                  <AssistantMessage key={turn.id} turn={turn} links={links} />
                ),
              )
            )}
          </div>
          <form onSubmit={(event) => void send(event)} className="border-t p-3">
            <Label htmlFor="playground-message" className="sr-only">
              Message
            </Label>
            <Textarea
              id="playground-message"
              rows={3}
              placeholder={
                noModels
                  ? "No models are available in this workspace."
                  : "Write a message… (Enter to send, Shift+Enter for a new line)"
              }
              value={draft}
              disabled={noModels}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onComposerKeyDown}
              className="resize-none"
            />
            <div className="mt-2 flex items-center justify-between gap-2">
              <p className="text-xs text-muted-foreground">
                {auto
                  ? `Automatic routing · ${STRATEGY_LABELS[strategy]}`
                  : `${selected.alias}${activeFallbacks.length ? ` → ${activeFallbacks.join(" → ")}` : ""}`}
              </p>
              {running ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => controllerRef.current?.abort()}
                >
                  <SquareIcon /> Stop
                </Button>
              ) : (
                <Button
                  type="submit"
                  size="sm"
                  disabled={!draft.trim() || noModels || models.isPending}
                >
                  <SendIcon /> Send
                </Button>
              )}
            </div>
          </form>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle>Request settings</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4">
            {models.isPending ? (
              <Skeleton className="h-16" />
            ) : models.isError ? (
              <ErrorState error={models.error} onRetry={() => void models.refetch()} />
            ) : noModels ? (
              <EmptyState
                icon={BoxesIcon}
                title="No models available"
                description="Models appear here when they are enabled and their provider is approved for this workspace's data classification."
                action={
                  can("model:read") && (
                    <Button asChild variant="outline" size="sm">
                      <Link to={orgPath("model-providers")}>Manage models</Link>
                    </Button>
                  )
                }
                className="px-3 py-6"
              />
            ) : (
              <>
                <FormField label="Model">
                  {(props) => (
                    <Select value={auto ? AUTO : selected.alias} onValueChange={setSelection}>
                      <SelectTrigger id={props.id}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={AUTO}>Route automatically</SelectItem>
                        {available.map((model) => (
                          <SelectItem key={model.alias} value={model.alias}>
                            {model.alias}
                            {model.simulated ? " (simulated)" : ""}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                </FormField>
                {auto ? (
                  <div className="grid gap-3">
                    <FormField label="Routing strategy">
                      {(props) => (
                        <Select
                          value={strategy}
                          onValueChange={(value) => setStrategy(value as RoutingStrategy)}
                        >
                          <SelectTrigger id={props.id}>
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {(Object.keys(STRATEGY_LABELS) as RoutingStrategy[]).map((value) => (
                              <SelectItem key={value} value={value}>
                                {STRATEGY_LABELS[value]}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      )}
                    </FormField>
                    <div className="flex items-center gap-2">
                      <Checkbox
                        id="routing-local"
                        checked={localOnly}
                        onCheckedChange={(checked) => setLocalOnly(checked === true)}
                      />
                      <Label htmlFor="routing-local" className="font-normal">
                        Local models only
                      </Label>
                    </div>
                    <div className="flex items-center gap-2">
                      <Checkbox
                        id="routing-approved"
                        checked={approvedOnly}
                        onCheckedChange={(checked) => setApprovedOnly(checked === true)}
                      />
                      <Label htmlFor="routing-approved" className="font-normal">
                        Approved models only
                      </Label>
                    </div>
                    {approvedOnly && unapproved.length > 0 && (
                      <p className="text-xs text-muted-foreground">
                        Skips{" "}
                        {unapproved.length === 1
                          ? "1 unapproved model"
                          : `${unapproved.length} unapproved models`}
                        : {unapproved.map((model) => model.alias).join(", ")}
                      </p>
                    )}
                    {available.every((model) => model.simulated) && <SimulatedBadge prominent />}
                  </div>
                ) : (
                  <>
                    <ModelSummary model={selected} />
                    {available.length > 1 && (
                      <fieldset className="grid gap-2">
                        <legend className="mb-1 text-sm font-medium">Fallbacks, in order</legend>
                        {available
                          .filter((model) => model.alias !== selected.alias)
                          .map((model) => {
                            const position = activeFallbacks.indexOf(model.alias);
                            const inputId = `fallback-${model.alias}`;
                            return (
                              <div key={model.alias} className="flex items-center gap-2">
                                <Checkbox
                                  id={inputId}
                                  checked={position !== -1}
                                  disabled={
                                    position === -1 && activeFallbacks.length >= MAX_FALLBACKS
                                  }
                                  onCheckedChange={(checked) =>
                                    toggleFallback(model.alias, checked === true)
                                  }
                                />
                                <Label
                                  htmlFor={inputId}
                                  className="font-mono text-[12.5px] font-normal"
                                >
                                  {model.alias}
                                </Label>
                                {position !== -1 && (
                                  <span className="text-xs text-muted-foreground">
                                    #{position + 1}
                                  </span>
                                )}
                              </div>
                            );
                          })}
                        <p className="text-xs text-muted-foreground">
                          Tried in this order if {selected.alias} fails before streaming starts.
                        </p>
                      </fieldset>
                    )}
                  </>
                )}
                <FormField
                  label="Reasoning"
                  hint="For reasoning models. Off disables thinking; reasoning text is never returned."
                >
                  {(props) => (
                    <Select
                      value={reasoning}
                      onValueChange={(value) => setReasoning(value as ReasoningEffort | "default")}
                    >
                      <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="default">
                          Model default
                          {selected?.default_reasoning_effort
                            ? ` (${REASONING_LABELS[selected.default_reasoning_effort]})`
                            : ""}
                        </SelectItem>
                        {(Object.keys(REASONING_LABELS) as ReasoningEffort[]).map((effort) => (
                          <SelectItem key={effort} value={effort}>
                            {REASONING_LABELS[effort]}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                </FormField>
                <div className="grid grid-cols-2 gap-3">
                  <FormField label="Temperature" errors={settingsErrors.temperature}>
                    {(props) => (
                      <Input
                        {...props}
                        inputMode="decimal"
                        placeholder="Default"
                        value={temperature}
                        onChange={(event) => setTemperature(event.target.value)}
                      />
                    )}
                  </FormField>
                  <FormField label="Max tokens" errors={settingsErrors.max_tokens}>
                    {(props) => (
                      <Input
                        {...props}
                        inputMode="numeric"
                        value={maxTokens}
                        onChange={(event) => setMaxTokens(event.target.value)}
                      />
                    )}
                  </FormField>
                </div>
                <div className="grid gap-1">
                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="playground-stream"
                      checked={streaming && streamingSupported}
                      disabled={!streamingSupported}
                      onCheckedChange={(checked) => setStreaming(checked === true)}
                    />
                    <Label htmlFor="playground-stream" className="font-normal">
                      Stream the response
                    </Label>
                  </div>
                  {!streamingSupported && (
                    <p className="text-xs text-muted-foreground">
                      {selected?.alias} does not support streaming.
                    </p>
                  )}
                </div>
                <FormField label="System prompt (optional)">
                  {(props) => (
                    <Textarea
                      {...props}
                      rows={4}
                      placeholder="You are a helpful assistant."
                      value={systemPrompt}
                      onChange={(event) => setSystemPrompt(event.target.value)}
                    />
                  )}
                </FormField>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}

export function PlaygroundPage() {
  const { workspaceSlug } = useParams();
  const { workspaces, orgPath } = useOrg();
  const workspace = workspaces.find((item) => item.slug === workspaceSlug);
  const detail = useWorkspaceDetail(workspace?.id);

  if (!workspace) {
    if (workspaces[0])
      return <Navigate to={orgPath(`w/${workspaces[0].slug}/playground`)} replace />;
    return (
      <EmptyState
        icon={BoxesIcon}
        title="No accessible workspace"
        description="Ask an Organization Administrator to grant you access to a workspace."
      />
    );
  }
  if (detail.isPending) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-96" />
      </div>
    );
  }
  if (detail.isError)
    return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  if (!detail.data.my_permissions.includes("model:invoke")) {
    return (
      <>
        <PageHeader eyebrow={`Workspace · ${workspace.name}`} title="Playground" />
        <EmptyState
          icon={ShieldAlertIcon}
          title="You can't use models in this workspace"
          description="Sending requests requires the model:invoke permission in this workspace."
        />
      </>
    );
  }
  // Remount per workspace so a conversation never leaks into another workspace.
  return <Playground key={workspace.id} workspace={workspace} />;
}
