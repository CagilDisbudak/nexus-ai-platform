import { useQuery } from "@tanstack/react-query";
import { FolderGit2Icon, PlusIcon, RefreshCwIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { useOrg } from "@/features/organizations/org-context";
import { ConnectRepositoryDialog } from "@/features/repositories/connect-repository-dialog";
import {
  isIndexing,
  SOURCE_LABELS,
  sourceDescription,
  statusVersion,
  versionCounts,
  versionLanguages,
} from "@/features/repositories/labels";
import { RepositoryProgress } from "@/features/repositories/repository-status";
import {
  useArchivePicker,
  useRepositoryActions,
} from "@/features/repositories/use-repository-actions";
import { type Repository, repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { formatRelative } from "@/lib/utils";

function Counts({ repository }: { repository: Repository }) {
  const counts = versionCounts(repository.current_version);
  if (counts.files === null) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="text-xs whitespace-nowrap tabular-nums" data-testid="repository-counts">
      {counts.files.toLocaleString("en")} files · {(counts.symbols ?? 0).toLocaleString("en")}{" "}
      symbols · {(counts.edges ?? 0).toLocaleString("en")} edges
    </span>
  );
}

function RepositoriesList({ workspace, permissions }: AgentsContext) {
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const canManage = permissions.has("repository:manage");
  const [connecting, setConnecting] = useState(false);
  const [deleting, setDeleting] = useState<Repository | null>(null);
  const [syncTarget, setSyncTarget] = useState<Repository | null>(null);
  const { sync, remove } = useRepositoryActions(workspace.id);
  const picker = useArchivePicker((file) => {
    if (syncTarget) sync.mutate({ repository: syncTarget, file });
  });
  const repositories = useQuery({
    queryKey: repositoryKeys.list(workspace.id),
    queryFn: () => repositoriesApi.list(workspace.id),
    // Follow indexing live while any repository's newest version is still being processed.
    refetchInterval: (query) =>
      query.state.data?.some((repository) => isIndexing(statusVersion(repository)?.status))
        ? 2000
        : false,
  });
  const detailHref = (repository: Repository) =>
    orgPath(`w/${workspace.slug}/repositories/${repository.id}`);

  const connectButton = canManage ? (
    <Button onClick={() => setConnecting(true)}>
      <PlusIcon /> Connect repository
    </Button>
  ) : undefined;

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Repositories"
        description="Code intelligence for agents and people: files, symbols, endpoints, a code graph with verified and inferred relationships, impact analysis, and semantic code search."
        actions={connectButton}
      />
      {repositories.isPending ? (
        <Card className="p-0">
          <TableSkeleton rows={3} columns={5} />
        </Card>
      ) : repositories.isError ? (
        <ErrorState error={repositories.error} onRetry={() => void repositories.refetch()} />
      ) : repositories.data.length === 0 ? (
        <EmptyState
          icon={FolderGit2Icon}
          title="No repositories yet"
          description={
            canManage
              ? "Connect the bundled Banking API sample, a public Git repository, or an archive."
              : "Repositories appear here once someone with repository:manage connects them."
          }
          action={connectButton}
        />
      ) : (
        <Card className="overflow-hidden p-0">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Repository</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Languages</TableHead>
                <TableHead>Analysis</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {repositories.data.map((repository) => {
                const version = statusVersion(repository);
                const busy = isIndexing(version?.status);
                return (
                  <TableRow key={repository.id} data-testid="repository-row">
                    <TableCell className="max-w-80 align-top">
                      <Link
                        to={detailHref(repository)}
                        className="font-medium hover:underline focus-visible:underline"
                      >
                        {repository.name}
                      </Link>
                      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <Badge variant="outline">{SOURCE_LABELS[repository.source.type]}</Badge>
                        <span className="truncate" title={sourceDescription(repository)}>
                          {sourceDescription(repository)}
                        </span>
                      </p>
                      <p className="text-[11px] text-muted-foreground">
                        Updated {formatRelative(repository.updated_at)}
                      </p>
                    </TableCell>
                    <TableCell className="align-top">
                      <RepositoryProgress version={version} />
                    </TableCell>
                    <TableCell className="align-top">
                      <div className="flex max-w-48 flex-wrap gap-1">
                        {versionLanguages(repository.current_version).map((language) => (
                          <Badge key={language} variant="secondary">
                            {language}
                          </Badge>
                        ))}
                      </div>
                    </TableCell>
                    <TableCell className="align-top">
                      <Counts repository={repository} />
                    </TableCell>
                    <TableCell className="text-right align-top">
                      <div className="flex justify-end gap-1">
                        <Button variant="outline" size="sm" asChild>
                          <Link to={detailHref(repository)}>Open</Link>
                        </Button>
                        {canManage && (
                          <>
                            <Button
                              variant="ghost"
                              size="icon"
                              aria-label={`Sync ${repository.name}`}
                              title={
                                repository.source.type === "archive"
                                  ? "Upload a new archive"
                                  : "Index the latest content again"
                              }
                              disabled={busy || sync.isPending}
                              onClick={() => {
                                if (repository.source.type === "archive") {
                                  setSyncTarget(repository);
                                  picker.open();
                                } else sync.mutate({ repository });
                              }}
                            >
                              <RefreshCwIcon />
                            </Button>
                            <Button
                              variant="ghost"
                              size="icon"
                              aria-label={`Delete ${repository.name}`}
                              onClick={() => setDeleting(repository)}
                            >
                              <Trash2Icon className="text-destructive" />
                            </Button>
                          </>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </Card>
      )}
      {picker.element}
      <ConnectRepositoryDialog
        open={connecting}
        onOpenChange={setConnecting}
        workspaceId={workspace.id}
        onConnected={(repository) => void navigate(detailHref(repository))}
      />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete ${deleting?.name ?? "repository"}?`}
        description="Agents can no longer use it, and its snapshots, analysis, and search vectors are purged. Executions keep their recorded results. This cannot be undone."
        confirmLabel="Delete repository"
        destructive
        onConfirm={() => (deleting ? remove.mutateAsync(deleting) : Promise.resolve())}
      />
    </>
  );
}

export function RepositoriesPage() {
  return (
    <AgentsWorkspaceGate
      suffix="repositories"
      title="Repositories"
      permission="repository:read"
      deniedDescription="Viewing repositories requires repository:read in this workspace."
    >
      {(context) => <RepositoriesList key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
