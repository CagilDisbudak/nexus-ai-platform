import { useQuery } from "@tanstack/react-query";
import { ArrowLeftIcon, HistoryIcon, TriangleAlertIcon } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { ClassificationBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/page-header";
import { ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { TOOL_LABELS } from "@/features/agents/labels";
import { SkillFormDialog } from "@/features/agents/skill-form-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { type SkillVersion, agentKeys, agentsApi } from "@/lib/api/agents";
import { formatDateTime, formatRelative } from "@/lib/utils";

function VersionDetails({ version }: { version: SkillVersion }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <ClassificationBadge value={version.security_classification} />
        {version.allowed_tools.map((tool) => (
          <Badge key={tool} variant="outline">
            {TOOL_LABELS[tool] ?? tool}
          </Badge>
        ))}
        {version.allowed_tools.length === 0 && (
          <span className="text-xs text-muted-foreground">No tools requested</span>
        )}
      </div>
      {version.warnings.length > 0 && (
        <ul aria-label="Warnings" className="space-y-1 text-sm text-warning">
          {version.warnings.map((warning) => (
            <li key={warning} className="flex items-start gap-1.5">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" /> {warning}
            </li>
          ))}
        </ul>
      )}
      <div>
        <h3 className="mb-1 text-xs font-medium text-muted-foreground">Instructions</h3>
        <pre className="max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap">
          {version.instructions}
        </pre>
      </div>
      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
          SKILL.md as submitted
        </summary>
        <pre className="mt-1 max-h-96 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap">
          {version.skill_md}
        </pre>
      </details>
      {version.files.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-medium text-muted-foreground">Files</h3>
          <ul className="space-y-0.5 font-mono text-xs">
            {version.files.map((file) => (
              <li key={file}>{file}</li>
            ))}
          </ul>
        </div>
      )}
      {(version.input_schema || version.output_schema) && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            Input and output schemas
          </summary>
          <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap">
            {JSON.stringify(
              { input_schema: version.input_schema, output_schema: version.output_schema },
              null,
              2,
            )}
          </pre>
        </details>
      )}
      <p className="font-mono text-[11px] break-all text-muted-foreground">
        sha256 {version.content_hash}
      </p>
    </div>
  );
}

function SkillDetail({ workspace, permissions }: AgentsContext) {
  const { skillId = "" } = useParams();
  const { orgPath } = useOrg();
  const [versioning, setVersioning] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const back = orgPath(`w/${workspace.slug}/skills`);
  const skill = useQuery({
    queryKey: agentKeys.skill(skillId),
    queryFn: () => agentsApi.skill(skillId),
  });
  const versions = useQuery({
    queryKey: agentKeys.skillVersions(skillId),
    queryFn: () => agentsApi.skillVersions(skillId),
    enabled: skill.isSuccess,
  });

  if (skill.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (skill.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Skills
          </Link>
        </Button>
        <ErrorState error={skill.error} onRetry={() => void skill.refetch()} />
      </div>
    );
  const data = skill.data;
  const shown =
    versions.data?.find((version) => version.id === selected) ?? data.latest_version ?? null;

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Skills · {workspace.name}
          </Link>
        }
        title={data.name}
        description={data.description}
        actions={
          permissions.has("agent:configure") && data.latest_version ? (
            <Button variant="outline" onClick={() => setVersioning(true)}>
              <HistoryIcon /> New version
            </Button>
          ) : undefined
        }
      />
      <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Version {shown?.version ?? "—"}</CardTitle>
            <CardDescription>
              Agents pin a specific version; a new version does not change existing agents.
            </CardDescription>
          </CardHeader>
          <CardContent>{shown && <VersionDetails version={shown} />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Versions</CardTitle>
          </CardHeader>
          <CardContent>
            {versions.isPending ? (
              <Skeleton className="h-24" />
            ) : versions.isError ? (
              <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />
            ) : (
              <ol aria-label="Skill versions" className="space-y-1">
                {versions.data.map((version) => (
                  <li key={version.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(version.id)}
                      aria-current={shown?.id === version.id ? "true" : undefined}
                      className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted aria-[current=true]:bg-secondary"
                    >
                      <span className="font-mono">{version.version}</span>
                      <span
                        className="text-xs text-muted-foreground"
                        title={formatDateTime(version.created_at)}
                      >
                        {formatRelative(version.created_at)}
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>
      <SkillFormDialog
        open={versioning}
        onOpenChange={setVersioning}
        workspaceId={workspace.id}
        skill={data}
      />
    </>
  );
}

export function SkillDetailPage() {
  return (
    <AgentsWorkspaceGate
      suffix="skills"
      title="Skills"
      permission="agent:read"
      deniedDescription="Viewing skills requires agent:read in this workspace."
    >
      {(context) => <SkillDetail key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
