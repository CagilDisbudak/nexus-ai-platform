import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  FileCodeIcon,
  FileTextIcon,
  FolderGit2Icon,
  HistoryIcon,
  LoaderCircleIcon,
  NetworkIcon,
  RadarIcon,
  RefreshCwIcon,
  SearchCodeIcon,
  Trash2Icon,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { TabList, type TabItem } from "@/components/common/tab-list";
import { tabPanelProps } from "@/components/common/tab-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { useOrg } from "@/features/organizations/org-context";
import { FilesTab } from "@/features/repositories/files-tab";
import { GraphTab } from "@/features/repositories/graph-tab";
import { ImpactTab } from "@/features/repositories/impact-tab";
import {
  isIndexing,
  SOURCE_LABELS,
  sourceDescription,
  statusVersion,
  versionCounts,
  versionLanguages,
} from "@/features/repositories/labels";
import { RepositoryProgress } from "@/features/repositories/repository-status";
import { SearchTab } from "@/features/repositories/search-tab";
import { SummaryTab } from "@/features/repositories/summary-tab";
import type { RepositoryTabProps } from "@/features/repositories/tab-props";
import {
  useArchivePicker,
  useRepositoryActions,
} from "@/features/repositories/use-repository-actions";
import { VersionsTab } from "@/features/repositories/versions-tab";
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";

type Tab = "files" | "graph" | "impact" | "search" | "summary" | "versions";

const TABS: TabItem<Tab>[] = [
  { value: "files", label: "Files", icon: FileCodeIcon },
  { value: "graph", label: "Graph", icon: NetworkIcon },
  { value: "impact", label: "Impact", icon: RadarIcon },
  { value: "search", label: "Search", icon: SearchCodeIcon },
  { value: "summary", label: "Summary", icon: FileTextIcon },
  { value: "versions", label: "Versions", icon: HistoryIcon },
];
const TAB_VALUES = new Set<string>(TABS.map((tab) => tab.value));

function RepositoryView({ workspace, permissions }: AgentsContext) {
  const { repositoryId = "" } = useParams();
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [deleting, setDeleting] = useState(false);
  const canManage = permissions.has("repository:manage");
  const { sync, remove } = useRepositoryActions(workspace.id);
  const repository = useQuery({
    queryKey: repositoryKeys.detail(repositoryId),
    queryFn: () => repositoriesApi.get(repositoryId),
    // Follow indexing live until the newest version is ready or failed.
    refetchInterval: (query) =>
      query.state.data && isIndexing(statusVersion(query.state.data)?.status) ? 2000 : false,
  });
  const picker = useArchivePicker((file) => {
    if (repository.data) sync.mutate({ repository: repository.data, file });
  });
  const back = orgPath(`w/${workspace.slug}/repositories`);

  if (repository.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-96" />
      </div>
    );
  if (repository.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Repositories
          </Link>
        </Button>
        <ErrorState error={repository.error} onRetry={() => void repository.refetch()} />
      </div>
    );

  const data = repository.data;
  const latest = statusVersion(data);
  const current = data.current_version;
  const busy = isIndexing(latest?.status);
  const requested = params.get("tab") ?? "files";
  const tab: Tab = TAB_VALUES.has(requested) ? (requested as Tab) : "files";
  const counts = versionCounts(current);

  const setTab = (value: Tab) =>
    setParams(value === "files" ? {} : { tab: value }, { replace: true });
  const openFile: RepositoryTabProps["openFile"] = (path, line, endLine) => {
    const next: Record<string, string> = { tab: "files", path };
    if (line) next.line = String(line);
    if (line && endLine) next.end = String(endLine);
    setParams(next);
  };
  const openImpact = (path: string) => setParams({ tab: "impact", impact: path });

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Repositories · {workspace.name}
          </Link>
        }
        title={
          <span className="inline-flex items-center gap-2">
            <FolderGit2Icon className="size-5 text-muted-foreground" />
            {data.name}
          </span>
        }
        description={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Badge variant="outline">{SOURCE_LABELS[data.source.type]}</Badge>
            <span className="break-all">{sourceDescription(data)}</span>
          </span>
        }
        actions={
          canManage ? (
            <>
              <Button
                variant="outline"
                disabled={busy || sync.isPending}
                onClick={() =>
                  data.source.type === "archive" ? picker.open() : sync.mutate({ repository: data })
                }
              >
                {busy ? <LoaderCircleIcon className="animate-spin" /> : <RefreshCwIcon />}
                {data.source.type === "archive" ? "Upload new archive" : "Sync"}
              </Button>
              <Button variant="outline" onClick={() => setDeleting(true)}>
                <Trash2Icon className="text-destructive" /> Delete
              </Button>
            </>
          ) : undefined
        }
      />
      {picker.element}
      <Card>
        <CardContent className="flex flex-wrap items-start gap-x-8 gap-y-3 pt-6 text-sm">
          <div>
            <p className="mb-1 text-xs text-muted-foreground">Newest version</p>
            <RepositoryProgress version={latest} />
          </div>
          {current && (
            <>
              <div>
                <p className="text-xs text-muted-foreground">Current version</p>
                <p>v{current.number}</p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Analysis</p>
                <p className="tabular-nums" data-testid="repository-counts">
                  {counts.files ?? 0} files · {counts.symbols ?? 0} symbols · {counts.edges ?? 0}{" "}
                  edges
                </p>
              </div>
              <div>
                <p className="text-xs text-muted-foreground">Languages</p>
                <div className="flex flex-wrap gap-1">
                  {versionLanguages(current).map((language) => (
                    <Badge key={language} variant="secondary">
                      {language}
                    </Badge>
                  ))}
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <TabList
        label="Repository views"
        idPrefix="repository"
        tabs={TABS}
        value={tab}
        onChange={setTab}
      />
      <div {...tabPanelProps("repository", tab)}>
        {tab === "versions" ? (
          <VersionsTab repository={data} />
        ) : !current ? (
          <EmptyState
            icon={busy ? LoaderCircleIcon : FolderGit2Icon}
            title={busy ? "Indexing the first version…" : "No analyzed version"}
            description={
              busy
                ? "Files, the code graph, and search become available as soon as indexing finishes."
                : "The latest version failed. Fix the source and sync again, or check the Versions tab for the error."
            }
          />
        ) : (
          (() => {
            const props: RepositoryTabProps = {
              repository: data,
              version: current,
              params,
              openFile,
              openImpact,
            };
            switch (tab) {
              case "graph":
                return <GraphTab {...props} />;
              case "impact":
                return <ImpactTab {...props} />;
              case "search":
                return <SearchTab {...props} />;
              case "summary":
                return <SummaryTab {...props} />;
              default:
                return <FilesTab {...props} />;
            }
          })()
        )}
      </div>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${data.name}?`}
        description="Agents can no longer use it, and its snapshots, analysis, and search vectors are purged. Executions keep their recorded results. This cannot be undone."
        confirmLabel="Delete repository"
        destructive
        onConfirm={async () => {
          await remove.mutateAsync(data);
          void navigate(back);
        }}
      />
    </>
  );
}

export function RepositoryDetailPage() {
  return (
    <AgentsWorkspaceGate
      suffix="repositories"
      title="Repositories"
      permission="repository:read"
      deniedDescription="Viewing repositories requires repository:read in this workspace."
    >
      {(context) => <RepositoryRoute key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}

function RepositoryRoute(context: AgentsContext) {
  const { repositoryId = "" } = useParams();
  return <RepositoryView key={repositoryId} {...context} />;
}
