import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DatabaseIcon, GaugeIcon, LoaderCircleIcon, PlayIcon, UploadIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { RUN_STATUS } from "@/features/evaluations/labels";
import { strategyBlocker } from "@/features/knowledge/retrieval";
import { type KnowledgeContext, KnowledgeWorkspaceGate } from "@/features/knowledge/workspace-gate";
import { useOrg } from "@/features/organizations/org-context";
import { type Dataset, evaluationKeys, evaluationsApi, type RunInput } from "@/lib/api/evaluations";
import {
  type AnswerMode,
  knowledgeApi,
  knowledgeKeys,
  type RetrievalStrategy,
} from "@/lib/api/knowledge";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatRelative } from "@/lib/utils";

export function EvaluationsPage() {
  return (
    <KnowledgeWorkspaceGate suffix="evaluations" title="Evaluations">
      {(context) => <Evaluations {...context} />}
    </KnowledgeWorkspaceGate>
  );
}

function Evaluations(context: KnowledgeContext) {
  const { workspace, permissions } = context;
  const canRead = permissions.has("evaluation:read");
  const canManage = permissions.has("evaluation:manage");
  const datasets = useQuery({
    queryKey: evaluationKeys.datasets(workspace.id),
    queryFn: () => evaluationsApi.datasets(workspace.id),
    enabled: canRead,
  });
  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Evaluations"
        description="Compare retrieval strategies on labeled questions. Deterministic metrics are computed from the labels; LLM-as-a-judge metrics are model opinions and are labeled as such."
      />
      {!canRead ? (
        <EmptyState
          icon={GaugeIcon}
          title="You can't view evaluations in this workspace"
          description="Viewing evaluations requires evaluation:read."
        />
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="space-y-4">
            {canManage && permissions.has("knowledge:query") && datasets.isSuccess && (
              <NewRun context={context} datasets={datasets.data.results} />
            )}
            <Runs context={context} />
          </div>
          <Datasets context={context} datasets={datasets} />
        </div>
      )}
    </>
  );
}

function Datasets({
  context: { workspace, permissions },
  datasets,
}: {
  context: KnowledgeContext;
  datasets: ReturnType<typeof useQuery<{ count: number; results: Dataset[] }>>;
}) {
  const queryClient = useQueryClient();
  const canManage = permissions.has("evaluation:manage");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: evaluationKeys.datasets(workspace.id) });
    void queryClient.invalidateQueries({ queryKey: knowledgeKeys.bases(workspace.id) });
  };
  const sample = useMutation({
    mutationFn: () => evaluationsApi.installSample(workspace.id),
    onSuccess: (result) => {
      toastSuccess(
        `Installed "${result.dataset.name}" with ${result.dataset.item_count} questions and ${result.documents.length} documents.`,
      );
      refresh();
    },
    onError: (error) => toastError(error),
  });
  const upload = useMutation({
    mutationFn: () => evaluationsApi.importDataset(workspace.id, name.trim(), file as File),
    onSuccess: (result) => {
      toastSuccess(`Imported ${result.imported} items.`);
      setName("");
      setFile(null);
      refresh();
    },
    onError: (error) => toastError(error),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <DatabaseIcon className="size-4" /> Datasets
        </CardTitle>
        <CardDescription>
          Questions with expected answers, relevant documents, and expected evidence.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {datasets.isPending ? (
          <Skeleton className="h-24" />
        ) : datasets.isError ? (
          <ErrorState error={datasets.error} onRetry={() => void datasets.refetch()} />
        ) : datasets.data.results.length === 0 ? (
          <p className="text-sm text-muted-foreground">No datasets yet.</p>
        ) : (
          <ul className="divide-y text-sm" aria-label="Datasets">
            {datasets.data.results.map((dataset) => (
              <li key={dataset.id} className="flex items-center gap-2 py-2">
                <span className="min-w-0 flex-1 truncate font-medium">{dataset.name}</span>
                <Badge variant="secondary">{dataset.source}</Badge>
                <span className="text-muted-foreground tabular-nums">
                  {dataset.item_count} items
                </span>
              </li>
            ))}
          </ul>
        )}
        {canManage && (
          <div className="space-y-3 border-t pt-3">
            <Button
              variant="outline"
              className="w-full"
              disabled={sample.isPending || !permissions.has("knowledge:manage")}
              onClick={() => sample.mutate()}
              title={
                permissions.has("knowledge:manage")
                  ? "Creates a knowledge base of synthetic bank policies and a 30-question dataset."
                  : "Installing the sample also needs knowledge:manage."
              }
            >
              {sample.isPending ? <LoaderCircleIcon className="animate-spin" /> : <DatabaseIcon />}
              Install the banking policies sample
            </Button>
            <form
              className="space-y-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (name.trim() && file) upload.mutate();
              }}
            >
              <FormField label="Import name">
                {(props) => (
                  <Input {...props} value={name} onChange={(e) => setName(e.target.value)} />
                )}
              </FormField>
              <FormField label="File (JSON, JSONL, or CSV)">
                {(props) => (
                  <Input
                    {...props}
                    type="file"
                    accept=".json,.jsonl,.csv"
                    onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                  />
                )}
              </FormField>
              <Button type="submit" size="sm" disabled={!name.trim() || !file || upload.isPending}>
                <UploadIcon /> Import
              </Button>
            </form>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function NewRun({
  context: { workspace, permissions },
  datasets,
}: {
  context: KnowledgeContext;
  datasets: Dataset[];
}) {
  const navigate = useNavigate();
  const { orgPath } = useOrg();
  const canInvoke = permissions.has("model:invoke");
  const bases = useQuery({
    queryKey: knowledgeKeys.bases(workspace.id),
    queryFn: () => knowledgeApi.bases(workspace.id),
  });
  const strategies = useQuery({
    queryKey: knowledgeKeys.strategies(workspace.id),
    queryFn: () => knowledgeApi.strategies(workspace.id),
  });
  const [datasetId, setDatasetId] = useState("");
  const [baseIds, setBaseIds] = useState<string[]>([]);
  const [selected, setSelected] = useState<RetrievalStrategy[]>(["classic", "rerank"]);
  const [topK, setTopK] = useState("5");
  const [mode, setMode] = useState<AnswerMode>("extractive");
  const [judge, setJudge] = useState("");
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: (body: RunInput) => evaluationsApi.createRun(body),
    onSuccess: (run) => navigate(orgPath(`w/${workspace.slug}/evaluations/runs/${run.id}`)),
    onError: (error) => toastError(error),
  });
  const dataset = datasetId || datasets[0]?.id || "";
  const knowledgeBases =
    baseIds.length > 0 ? baseIds : (bases.data?.slice(0, 1).map((kb) => kb.id) ?? []);

  function submit(event: FormEvent) {
    event.preventDefault();
    const k = Number(topK);
    if (!dataset) return setError("Create or import a dataset first.");
    if (knowledgeBases.length === 0) return setError("Choose at least one knowledge base.");
    if (selected.length === 0) return setError("Choose at least one strategy.");
    if (!Number.isInteger(k) || k < 1 || k > 20) return setError("K must be 1 to 20.");
    setError(null);
    create.mutate({
      workspace_id: workspace.id,
      dataset_id: dataset,
      knowledge_base_ids: knowledgeBases,
      strategies: selected,
      top_k: k,
      mode,
      ...(judge.trim() ? { judge_model: judge.trim() } : {}),
    });
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <PlayIcon className="size-4" /> New evaluation run
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form className="space-y-4" onSubmit={submit} aria-label="New evaluation run">
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label="Dataset">
              {(props) => (
                <select
                  {...props}
                  className="h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                  value={dataset}
                  onChange={(event) => setDatasetId(event.target.value)}
                >
                  {datasets.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} ({item.item_count})
                    </option>
                  ))}
                </select>
              )}
            </FormField>
            <fieldset className="space-y-1 text-sm">
              <legend className="font-medium">Knowledge bases</legend>
              {bases.data?.map((kb) => (
                <div key={kb.id} className="flex items-center gap-2">
                  <Checkbox
                    id={`run-kb-${kb.id}`}
                    checked={knowledgeBases.includes(kb.id)}
                    onCheckedChange={(value) =>
                      setBaseIds(
                        value === true
                          ? [...knowledgeBases, kb.id]
                          : knowledgeBases.filter((id) => id !== kb.id),
                      )
                    }
                  />
                  <Label htmlFor={`run-kb-${kb.id}`}>{kb.name}</Label>
                </div>
              ))}
            </fieldset>
          </div>
          <fieldset className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <legend className="mb-1 text-sm font-medium">Strategies</legend>
            {strategies.data?.map((info) => {
              const blocker = strategyBlocker(info, canInvoke);
              return (
                <div
                  key={info.key}
                  className="flex items-center gap-2 text-sm"
                  title={blocker ?? info.description}
                >
                  <Checkbox
                    id={`run-strategy-${info.key}`}
                    disabled={blocker !== null}
                    checked={selected.includes(info.key)}
                    onCheckedChange={(value) =>
                      setSelected((current) =>
                        value === true
                          ? [...current, info.key]
                          : current.filter((key) => key !== info.key),
                      )
                    }
                  />
                  <Label
                    htmlFor={`run-strategy-${info.key}`}
                    className={blocker ? "opacity-60" : ""}
                  >
                    {info.label}
                  </Label>
                </div>
              );
            })}
          </fieldset>
          <div className="grid gap-3 sm:grid-cols-3">
            <FormField label="K (top passages)">
              {(props) => (
                <Input {...props} value={topK} onChange={(e) => setTopK(e.target.value)} />
              )}
            </FormField>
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
            <FormField label="Judge model (LLM-as-a-judge)">
              {(props) => (
                <Input
                  {...props}
                  placeholder="None: deterministic metrics only"
                  disabled={!canInvoke}
                  value={judge}
                  onChange={(event) => setJudge(event.target.value)}
                />
              )}
            </FormField>
          </div>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={create.isPending || datasets.length === 0}>
            {create.isPending ? <LoaderCircleIcon className="animate-spin" /> : <PlayIcon />}
            Start run
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Runs({ context: { workspace } }: { context: KnowledgeContext }) {
  const { orgPath } = useOrg();
  const runs = useQuery({
    queryKey: evaluationKeys.runs(workspace.id),
    queryFn: () => evaluationsApi.runs(workspace.id),
    refetchInterval: (query) =>
      query.state.data?.results.some((run) => run.status === "queued" || run.status === "running")
        ? 3000
        : false,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <GaugeIcon className="size-4" /> Runs
        </CardTitle>
      </CardHeader>
      <CardContent>
        {runs.isPending ? (
          <Skeleton className="h-24" />
        ) : runs.isError ? (
          <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />
        ) : runs.data.results.length === 0 ? (
          <EmptyState
            icon={GaugeIcon}
            title="No evaluation runs yet"
            description="Install the sample or import a dataset, then start a run."
          />
        ) : (
          <ul className="divide-y text-sm" aria-label="Evaluation runs">
            {runs.data.results.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-2 py-2">
                <Link
                  to={orgPath(`w/${workspace.slug}/evaluations/runs/${run.id}`)}
                  className="min-w-0 flex-1 truncate font-medium hover:underline"
                >
                  {run.name}
                </Link>
                <Badge variant={RUN_STATUS[run.status].variant}>
                  {RUN_STATUS[run.status].label}
                </Badge>
                <span className="text-muted-foreground tabular-nums">
                  {run.progress.completed + run.progress.failed}/{run.progress.total}
                </span>
                <span className="text-muted-foreground">{run.strategies.length} strategies</span>
                <span className="text-muted-foreground">{formatRelative(run.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
