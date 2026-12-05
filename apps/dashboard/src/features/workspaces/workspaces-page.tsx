import { ArrowRightIcon, BoxesIcon, PencilIcon, PlusIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { ClassificationBadge } from "@/components/common/badges";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useOrg } from "@/features/organizations/org-context";
import { WorkspaceFormDialog } from "@/features/workspaces/workspace-form-dialog";
import type { Workspace } from "@/lib/api/types";
import { formatDate } from "@/lib/utils";

export function WorkspacesPage() {
  const { organization, workspaces, can, workspacePath, currentWorkspace } = useOrg();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Workspace | null>(null);
  const canCreate = can("workspace:create");
  const canUpdate = can("workspace:update");

  return (
    <>
      <PageHeader
        title="Workspaces"
        description="Isolated environments for agents, knowledge, and automation. You see the workspaces you can access."
        actions={
          canCreate && (
            <Button onClick={() => setCreating(true)}>
              <PlusIcon /> New workspace
            </Button>
          )
        }
      />
      {workspaces.length === 0 ? (
        <EmptyState
          icon={BoxesIcon}
          title="No workspaces available"
          description={
            canCreate
              ? "Create the first workspace for your team."
              : "Ask an administrator for access."
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {workspaces.map((workspace) => (
            <Card key={workspace.id} className="gap-4 p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2">
                    <h2 className="truncate font-semibold">{workspace.name}</h2>
                    {workspace.is_default && <Badge variant="secondary">Default</Badge>}
                    {workspace.id === currentWorkspace?.id && <Badge>Current</Badge>}
                  </div>
                  <Mono>{workspace.slug}</Mono>
                </div>
                <ClassificationBadge value={workspace.data_classification} />
              </div>
              <p className="line-clamp-2 min-h-10 text-sm text-muted-foreground">
                {workspace.description || "No description."}
              </p>
              <div className="flex items-center justify-between border-t pt-3">
                <span className="text-xs text-muted-foreground">
                  Created {formatDate(workspace.created_at)}
                </span>
                <div className="flex gap-1">
                  {canUpdate && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setEditing(workspace)}
                      aria-label={`Edit ${workspace.name}`}
                    >
                      <PencilIcon /> Edit
                    </Button>
                  )}
                  <Button variant="outline" size="sm" asChild>
                    <Link to={workspacePath(workspace)}>
                      Open <ArrowRightIcon />
                    </Link>
                  </Button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
      {creating && (
        <WorkspaceFormDialog open onOpenChange={setCreating} organizationId={organization.id} />
      )}
      {editing && (
        <WorkspaceFormDialog
          open
          onOpenChange={(open) => !open && setEditing(null)}
          organizationId={organization.id}
          workspace={editing}
        />
      )}
    </>
  );
}
