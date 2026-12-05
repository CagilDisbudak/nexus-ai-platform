import { BoxIcon, CheckIcon, ChevronsUpDownIcon, Settings2Icon } from "lucide-react";
import { useNavigate } from "react-router";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useOrg } from "@/features/organizations/org-context";
import { cn } from "@/lib/utils";

export function WorkspaceSwitcher({ collapsed = false }: { collapsed?: boolean }) {
  const navigate = useNavigate();
  const { workspaces, currentWorkspace, workspacePath, orgPath } = useOrg();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Switch workspace"
        className={cn(
          "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
          collapsed && "justify-center px-0",
        )}
      >
        <BoxIcon className="size-4 shrink-0 text-muted-foreground" />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1 truncate">
              <span className="text-muted-foreground">Workspace · </span>
              {currentWorkspace?.name ?? "None"}
            </span>
            <ChevronsUpDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
          </>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>Workspaces you can access</DropdownMenuLabel>
        {workspaces.map((workspace) => (
          <DropdownMenuItem
            key={workspace.id}
            onSelect={() => void navigate(workspacePath(workspace))}
          >
            <BoxIcon />
            <span className="min-w-0 flex-1 truncate">{workspace.name}</span>
            {workspace.id === currentWorkspace?.id && <CheckIcon className="!text-primary" />}
          </DropdownMenuItem>
        ))}
        {workspaces.length === 0 && (
          <p className="px-2 py-1.5 text-xs text-muted-foreground">No accessible workspaces.</p>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void navigate(orgPath("workspaces"))}>
          <Settings2Icon /> Manage workspaces
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
