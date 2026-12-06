import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon, LibraryIcon, PlusIcon, PuzzleIcon, TriangleAlertIcon } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { ClassificationBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { TOOL_LABELS } from "@/features/agents/labels";
import { SkillFormDialog } from "@/features/agents/skill-form-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { type CatalogSkill, type Skill, agentKeys, agentsApi } from "@/lib/api/agents";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatRelative } from "@/lib/utils";

type Tab = "installed" | "catalog";

function ToolList({ tools }: { tools: string[] }) {
  if (tools.length === 0)
    return <span className="text-xs text-muted-foreground">No tools requested</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {tools.map((tool) => (
        <Badge key={tool} variant="outline">
          {TOOL_LABELS[tool] ?? tool}
        </Badge>
      ))}
    </div>
  );
}

function LoadingGrid() {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" role="status" aria-label="Loading">
      {[0, 1, 2].map((index) => (
        <Skeleton key={index} className="h-40" />
      ))}
    </div>
  );
}

function InstalledSkills({
  workspace,
  canConfigure,
  onCreate,
}: AgentsContext & { canConfigure: boolean; onCreate: () => void }) {
  const { orgPath } = useOrg();
  const skills = useQuery({
    queryKey: agentKeys.skills(workspace.id),
    queryFn: () => agentsApi.skills(workspace.id),
  });
  if (skills.isPending) return <LoadingGrid />;
  if (skills.isError)
    return <ErrorState error={skills.error} onRetry={() => void skills.refetch()} />;
  if (skills.data.length === 0)
    return (
      <EmptyState
        icon={PuzzleIcon}
        title="No skills installed"
        description="Install one from the catalog or create your own from a SKILL.md."
        action={
          canConfigure ? (
            <Button onClick={onCreate}>
              <PlusIcon /> Create skill
            </Button>
          ) : undefined
        }
      />
    );
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {skills.data.map((skill) => (
        <SkillCard
          key={skill.id}
          skill={skill}
          href={orgPath(`w/${workspace.slug}/skills/${skill.id}`)}
        />
      ))}
    </div>
  );
}

function SkillCard({ skill, href }: { skill: Skill; href: string }) {
  const version = skill.latest_version;
  return (
    <Card className="flex flex-col">
      <CardHeader className="flex-col justify-start gap-1">
        <CardTitle className="flex items-center gap-2 text-base">
          <Link to={href} className="hover:underline focus-visible:underline">
            {skill.name}
          </Link>
          {version && (
            <span className="font-mono text-xs font-normal text-muted-foreground">
              {version.version}
            </span>
          )}
        </CardTitle>
        <CardDescription className="line-clamp-2">{skill.description}</CardDescription>
      </CardHeader>
      <CardContent className="mt-auto space-y-3">
        {version && <ToolList tools={version.allowed_tools} />}
        {version && version.warnings.length > 0 && (
          <p className="flex items-center gap-1.5 text-xs text-warning">
            <TriangleAlertIcon className="size-3.5" /> {version.warnings.length} warning(s) to
            review
          </p>
        )}
        <div className="flex items-center justify-between gap-2 border-t pt-3">
          {version ? <ClassificationBadge value={version.security_classification} /> : <span />}
          <span className="text-xs text-muted-foreground">
            Updated {formatRelative(skill.updated_at)}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

function Catalog({ workspace, canConfigure }: AgentsContext & { canConfigure: boolean }) {
  const queryClient = useQueryClient();
  const catalog = useQuery({
    queryKey: agentKeys.catalog(workspace.id),
    queryFn: () => agentsApi.catalog(workspace.id),
  });
  const install = useMutation({
    mutationFn: (entry: CatalogSkill) => agentsApi.installCatalogSkill(workspace.id, entry.name),
    onSuccess: async (skill) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.catalog(workspace.id) });
      await queryClient.invalidateQueries({ queryKey: agentKeys.skills(workspace.id) });
      toastSuccess("Skill installed", `${skill.name} ${skill.latest_version?.version ?? ""}`);
    },
    onError: (error) => toastError(error),
  });
  if (catalog.isPending) return <LoadingGrid />;
  if (catalog.isError)
    return <ErrorState error={catalog.error} onRetry={() => void catalog.refetch()} />;
  if (catalog.data.length === 0)
    return (
      <EmptyState
        icon={LibraryIcon}
        title="The catalog is empty"
        description="No example skills are bundled with this installation."
      />
    );
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {catalog.data.map((entry) => {
        const current = entry.installed_version === entry.version;
        return (
          <Card key={entry.name} role="article" className="flex flex-col" aria-label={entry.name}>
            <CardHeader className="flex-col justify-start gap-1">
              <CardTitle className="flex items-center gap-2 text-base">
                {entry.name}
                <span className="font-mono text-xs font-normal text-muted-foreground">
                  {entry.version}
                </span>
              </CardTitle>
              <CardDescription className="line-clamp-3">{entry.description}</CardDescription>
            </CardHeader>
            <CardContent className="mt-auto space-y-3">
              <ToolList tools={entry.allowed_tools} />
              <div className="flex items-center justify-between gap-2 border-t pt-3">
                <ClassificationBadge value={entry.security_classification} />
                {current ? (
                  <Badge variant="success">Installed</Badge>
                ) : canConfigure ? (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={install.isPending}
                    onClick={() => install.mutate(entry)}
                    aria-label={`Install ${entry.name}`}
                  >
                    <DownloadIcon />
                    {entry.installed_version ? `Update from ${entry.installed_version}` : "Install"}
                  </Button>
                ) : entry.installed_version ? (
                  <Badge variant="secondary">{entry.installed_version} installed</Badge>
                ) : null}
              </div>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

function SkillsTabs(context: AgentsContext) {
  const { workspace, permissions } = context;
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const canConfigure = permissions.has("agent:configure");
  const tab: Tab = params.get("tab") === "catalog" ? "catalog" : "installed";
  const tabs: { value: Tab; label: string }[] = [
    { value: "installed", label: "Installed" },
    { value: "catalog", label: "Catalog" },
  ];

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Skills"
        description="Versioned instruction packages for agents. A skill can ask for tools but never grants them."
        actions={
          canConfigure ? (
            <Button onClick={() => setCreating(true)}>
              <PlusIcon /> Create skill
            </Button>
          ) : undefined
        }
      />
      <div role="tablist" aria-label="Skill views" className="inline-flex rounded-md border p-0.5">
        {tabs.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            id={`skills-tab-${item.value}`}
            aria-selected={tab === item.value}
            aria-controls={`skills-panel-${item.value}`}
            onClick={() =>
              setParams(item.value === "catalog" ? { tab: "catalog" } : {}, { replace: true })
            }
            className={cn(
              "rounded-[5px] px-3 py-1 text-sm transition-colors",
              tab === item.value
                ? "bg-secondary font-medium text-secondary-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`skills-panel-${tab}`} aria-labelledby={`skills-tab-${tab}`}>
        {tab === "installed" ? (
          <InstalledSkills
            {...context}
            canConfigure={canConfigure}
            onCreate={() => setCreating(true)}
          />
        ) : (
          <Catalog {...context} canConfigure={canConfigure} />
        )}
      </div>
      <SkillFormDialog
        open={creating}
        onOpenChange={setCreating}
        workspaceId={workspace.id}
        skill={null}
        onCreated={() => setParams({}, { replace: true })}
      />
    </>
  );
}

export function SkillsPage() {
  return (
    <AgentsWorkspaceGate
      suffix="skills"
      title="Skills"
      permission="agent:read"
      deniedDescription="Viewing skills requires agent:read in this workspace."
    >
      {(context) => <SkillsTabs key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
