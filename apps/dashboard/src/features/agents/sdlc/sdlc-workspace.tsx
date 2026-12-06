import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ClipboardListIcon,
  FileBarChartIcon,
  FileCodeIcon,
  FileDiffIcon,
  FileTextIcon,
  FlaskConicalIcon,
  FolderGit2Icon,
  ListChecksIcon,
  ShieldCheckIcon,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { EmptyState, ErrorState } from "@/components/common/states";
import { TabList, type TabItem } from "@/components/common/tab-list";
import { tabPanelProps } from "@/components/common/tab-panel";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { TimelineEntry } from "@/features/agents/execution-stream";
import { isTerminal } from "@/features/agents/labels";
import { parseUnifiedDiff } from "@/features/agents/sdlc/diff";
import { DiffTab, type RecordedDiff } from "@/features/agents/sdlc/diff-tab";
import { PlanTab } from "@/features/agents/sdlc/plan-tab";
import { ReportView } from "@/features/agents/sdlc/report-view";
import {
  RunMeta,
  SecurityFindingsView,
  TestResultsView,
} from "@/features/agents/sdlc/result-views";
import {
  asSecurityResults,
  asTestResults,
  latestRun,
  pickSandbox,
} from "@/features/agents/sdlc/results";
import { SandboxFilesTab } from "@/features/agents/sdlc/sandbox-files-tab";
import { SandboxStatusBadge } from "@/features/agents/sdlc/sandbox-parts";
import { deriveStages } from "@/features/agents/sdlc/stages";
import { StagesChecklist } from "@/features/agents/sdlc/stages-tab";
import { useOrg } from "@/features/organizations/org-context";
import { type ExecutionDetail, agentKeys, agentsApi } from "@/lib/api/agents";
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { sandboxesApi, sandboxKeys } from "@/lib/api/sandboxes";
import type { Workspace } from "@/lib/api/types";
import { shortId } from "@/lib/utils";

type Tab = "stages" | "files" | "diff" | "tests" | "security" | "plan" | "report" | "artifacts";

const POLL_MS = 5000;

interface WorkspaceProps {
  /** The execution being viewed (the root or one of its sub-agents). */
  execution: ExecutionDetail;
  entries: TimelineEntry[];
  workspace: Workspace;
  permissions: ReadonlySet<string>;
  approvalHref: (approvalId: string) => string;
}

/**
 * Shown for executions that work on a repository (`context.repository_id`, inherited by sub-agents):
 * stages, the sandbox's files and diff, test and scan results, the plan, the factual report, and artifacts.
 */
export function SdlcWorkspacePanel(props: WorkspaceProps) {
  const { execution } = props;
  const own = execution.context?.repository_id ?? null;
  const isRoot = execution.depth === 0;
  // A sub-agent's root decides (sub-agents inherit the context; older runs may not carry it).
  const root = useQuery({
    queryKey: agentKeys.execution(execution.root_execution_id),
    queryFn: () => agentsApi.execution(execution.root_execution_id),
    enabled: !isRoot,
    refetchInterval: (query) =>
      query.state.data && !isTerminal(query.state.data.status) ? POLL_MS : false,
  });
  const rootData = isRoot ? execution : root.data;
  const repositoryId = rootData?.context?.repository_id ?? own;
  if (!repositoryId) return null;
  if (!rootData)
    return root.isError ? null : <Skeleton className="h-40" role="status" aria-label="Loading" />;
  return <SdlcWorkspace {...props} root={rootData} repositoryId={repositoryId} />;
}

function SdlcWorkspace({
  root,
  repositoryId,
  entries,
  workspace,
  permissions,
  approvalHref,
}: WorkspaceProps & { root: ExecutionDetail; repositoryId: string }) {
  const { orgPath, can } = useOrg();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("stages");
  const active = !isTerminal(root.status);
  const canReadRepositories = permissions.has("repository:read");
  const canReadApprovals = permissions.has("approval:read") || can("approval:read");
  const executionHref = (id: string) => orgPath(`w/${workspace.slug}/executions/${id}`);

  const repository = useQuery({
    queryKey: repositoryKeys.detail(repositoryId),
    queryFn: () => repositoriesApi.get(repositoryId),
    enabled: canReadRepositories,
    retry: false,
  });
  const sandboxes = useQuery({
    queryKey: sandboxKeys.forExecution(workspace.id, root.id),
    queryFn: () => sandboxesApi.list(workspace.id, root.id),
    enabled: canReadRepositories,
    refetchInterval: active ? POLL_MS : false,
  });
  const sandbox = pickSandbox(sandboxes.data ?? []);
  const live = sandbox?.status === "ready";
  const runs = useQuery({
    queryKey: sandboxKeys.runs(sandbox?.id ?? ""),
    queryFn: () => sandboxesApi.runs(sandbox?.id ?? ""),
    enabled: Boolean(sandbox),
    refetchInterval: active ? POLL_MS : false,
  });
  const report = useQuery({
    queryKey: agentKeys.report(root.id),
    queryFn: () => agentsApi.report(root.id),
    refetchInterval: active ? POLL_MS : false,
  });
  const liveDiff = useQuery({
    queryKey: sandboxKeys.diff(sandbox?.id ?? ""),
    queryFn: () => sandboxesApi.diff(sandbox?.id ?? ""),
    enabled: live && (tab === "files" || tab === "diff"),
  });

  // When the run changes state (for example it finishes), refresh what it produced once more.
  const lastStatus = useRef(root.status);
  useEffect(() => {
    if (lastStatus.current === root.status) return;
    lastStatus.current = root.status;
    void queryClient.invalidateQueries({ queryKey: agentKeys.report(root.id) });
    void queryClient.invalidateQueries({
      queryKey: sandboxKeys.forExecution(workspace.id, root.id),
    });
    if (sandbox) void queryClient.invalidateQueries({ queryKey: ["sandboxes", sandbox.id] });
  }, [root.status, root.id, workspace.id, sandbox, queryClient]);

  const stages = useMemo(
    () =>
      deriveStages({
        rootExecutionId: root.id,
        rootStatus: root.status,
        rootErrorCode: root.error_code,
        invocations: root.tool_invocations,
        children: root.children,
        events: entries,
      }),
    [root, entries],
  );

  const testsRun = latestRun(runs.data, "tests");
  const scanRun = latestRun(runs.data, "security_scan");
  const tests = asTestResults(testsRun?.results) ?? asTestResults(report.data?.tests);
  const security = asSecurityResults(scanRun?.results) ?? asSecurityResults(report.data?.security);

  const recorded = useMemo<RecordedDiff | null>(() => {
    const run = latestRun(runs.data, "diff");
    if (run?.stdout)
      return {
        diff: run.stdout,
        stat: typeof run.results?.stat === "string" ? run.results.stat : null,
        recordedAt: run.created_at,
        truncated: run.stdout_truncated,
      };
    const call = root.tool_invocations
      .filter((item) => item.tool === "sandbox_diff" && item.status === "completed")
      .sort((a, b) => a.started_at.localeCompare(b.started_at))
      .at(-1);
    const text = call?.result?.diff;
    if (typeof text === "string" && text)
      return {
        diff: text,
        stat: typeof call?.result?.stat === "string" ? call.result.stat : null,
        recordedAt: call?.completed_at ?? call?.started_at ?? root.created_at,
        truncated: call?.result?.truncated === true,
      };
    return null;
  }, [runs.data, root]);
  const changed = useMemo(
    () =>
      new Map(
        parseUnifiedDiff(liveDiff.data?.diff ?? recorded?.diff ?? "").map((file) => [
          file.path,
          file.kind,
        ]),
      ),
    [liveDiff.data, recorded],
  );
  const artifacts = report.data?.artifacts ?? root.artifacts;
  const doneStages = stages.filter((stage) => stage.state === "done").length;

  const tabs: TabItem<Tab>[] = [
    {
      value: "stages",
      label: "Stages",
      icon: ListChecksIcon,
      badge: `${doneStages}/${stages.length}`,
    },
    { value: "files", label: "Files", icon: FileCodeIcon },
    { value: "diff", label: "Diff", icon: FileDiffIcon, badge: changed.size || undefined },
    {
      value: "tests",
      label: "Tests",
      icon: FlaskConicalIcon,
      badge: tests ? `${tests.passed}/${tests.total}` : undefined,
    },
    {
      value: "security",
      label: "Security",
      icon: ShieldCheckIcon,
      badge: security ? (security.total ?? 0) : undefined,
    },
    { value: "plan", label: "Plan", icon: ClipboardListIcon },
    { value: "report", label: "Report", icon: FileBarChartIcon },
    {
      value: "artifacts",
      label: "Artifacts",
      icon: FileTextIcon,
      badge: artifacts.length || undefined,
    },
  ];

  const sandboxError = !canReadRepositories ? (
    <EmptyState
      icon={FolderGit2Icon}
      title="Sandbox details need repository:read"
      description="Ask an administrator for repository access in this workspace."
    />
  ) : sandboxes.isError ? (
    <ErrorState error={sandboxes.error} onRetry={() => void sandboxes.refetch()} />
  ) : sandboxes.isPending ? (
    <Skeleton className="h-64" role="status" aria-label="Loading sandbox" />
  ) : null;

  function panel() {
    switch (tab) {
      case "stages":
        return <StagesChecklist stages={stages} approvalHref={approvalHref} />;
      case "files":
        return sandboxError ?? <SandboxFilesTab sandbox={sandbox} changed={changed} />;
      case "diff":
        return sandboxError ?? <DiffTab sandbox={sandbox} recorded={recorded} />;
      case "tests":
        if (runs.isPending && sandbox)
          return <Skeleton className="h-48" role="status" aria-label="Loading runs" />;
        return tests ? (
          <div className="space-y-2">
            {testsRun ? (
              <RunMeta run={testsRun} />
            ) : (
              <p className="text-xs text-muted-foreground">From the execution report.</p>
            )}
            <TestResultsView results={tests} />
          </div>
        ) : runs.isError ? (
          <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />
        ) : (
          <EmptyState
            icon={FlaskConicalIcon}
            title="No test run yet"
            description="QA and Developer run the test suite in the sandbox (pytest, no network); its results appear here."
          />
        );
      case "security":
        if (runs.isPending && sandbox)
          return <Skeleton className="h-48" role="status" aria-label="Loading runs" />;
        return security ? (
          <div className="space-y-2">
            {scanRun ? (
              <RunMeta run={scanRun} />
            ) : (
              <p className="text-xs text-muted-foreground">From the execution report.</p>
            )}
            <SecurityFindingsView results={security} />
          </div>
        ) : runs.isError ? (
          <ErrorState error={runs.error} onRetry={() => void runs.refetch()} />
        ) : (
          <EmptyState
            icon={ShieldCheckIcon}
            title="No security scan yet"
            description="The Security agent scans the changed code with Bandit in the sandbox; findings appear here."
          />
        );
      case "plan":
        return (
          <PlanTab
            invocations={root.tool_invocations}
            entries={entries}
            approvalHref={approvalHref}
            canReadApprovals={canReadApprovals}
          />
        );
      case "report":
        if (report.isPending)
          return <Skeleton className="h-64" role="status" aria-label="Loading report" />;
        if (report.isError)
          return <ErrorState error={report.error} onRetry={() => void report.refetch()} />;
        return (
          <ReportView
            report={report.data}
            executionHref={executionHref}
            approvalHref={approvalHref}
          />
        );
      case "artifacts":
        return artifacts.length === 0 ? (
          <EmptyState
            icon={FileTextIcon}
            title="No artifacts yet"
            description="The lead saves its final Markdown report with create_report."
          />
        ) : (
          <div className="grid gap-3">
            {artifacts.map((artifact) => (
              <article key={artifact.id} aria-label={artifact.title} className="space-y-1">
                <h3 className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
                  <FileTextIcon className="size-4 text-muted-foreground" /> {artifact.title}
                  <Badge variant="outline">{artifact.kind}</Badge>
                  {artifact.execution_id !== root.id && (
                    <Link
                      to={executionHref(artifact.execution_id)}
                      className="text-xs font-normal underline-offset-2 hover:underline"
                    >
                      from {shortId(artifact.execution_id)}
                    </Link>
                  )}
                </h3>
                <pre className="max-h-[480px] overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap">
                  {artifact.content}
                </pre>
              </article>
            ))}
          </div>
        );
    }
  }

  return (
    <Card data-testid="sdlc-workspace" role="region" aria-label="SDLC workspace">
      <CardHeader className="gap-2">
        <CardTitle className="flex flex-wrap items-center gap-2">
          Agentic SDLC workspace
          {sandbox && <SandboxStatusBadge sandbox={sandbox} />}
        </CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-1.5">
          <FolderGit2Icon className="size-4" />
          Repository{" "}
          {repository.data ? (
            <Link
              to={orgPath(`w/${workspace.slug}/repositories/${repositoryId}`)}
              className="font-medium underline-offset-2 hover:underline"
            >
              {repository.data.name}
            </Link>
          ) : (
            <span className="font-mono">{shortId(repositoryId)}</span>
          )}
          {!sandbox && sandboxes.isSuccess && <span>· no sandbox yet</span>}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <TabList label="SDLC views" idPrefix="sdlc" tabs={tabs} value={tab} onChange={setTab} />
        <div {...tabPanelProps("sdlc", tab)}>{panel()}</div>
      </CardContent>
    </Card>
  );
}
