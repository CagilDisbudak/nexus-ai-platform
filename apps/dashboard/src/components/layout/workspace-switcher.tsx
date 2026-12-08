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
import { useI18n } from "@/lib/i18n";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";

export function WorkspaceSwitcher() {
  const navigate = useNavigate();
  const { workspaces, currentWorkspace, workspacePath, orgPath } = useOrg();
  const { t } = useI18n();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Switch workspace"
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <BoxIcon className="size-4 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate">
          {currentWorkspace?.name ?? t("None")}
          {currentWorkspace && (
            <span className="text-muted-foreground">
              {" · "}
              {t(CLASSIFICATION_LABELS[currentWorkspace.data_classification])}
            </span>
          )}
        </span>
        <ChevronsUpDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>{t("Workspaces you can access")}</DropdownMenuLabel>
        {workspaces.map((workspace) => (
          <DropdownMenuItem
            key={workspace.id}
            onSelect={() => void navigate(workspacePath(workspace))}
          >
            <BoxIcon />
            <span className="min-w-0 flex-1 truncate">{workspace.name}</span>
            {workspace.id === currentWorkspace?.id && <CheckIcon className="!text-signal" />}
          </DropdownMenuItem>
        ))}
        {workspaces.length === 0 && (
          <p className="px-2 py-1.5 text-xs text-muted-foreground">
            {t("No accessible workspaces.")}
          </p>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void navigate(orgPath("workspaces"))}>
          <Settings2Icon /> {t("Manage workspaces")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
