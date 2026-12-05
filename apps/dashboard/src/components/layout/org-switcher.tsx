import { CheckIcon, ChevronsUpDownIcon, PlusIcon } from "lucide-react";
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
import { useOrganizations } from "@/features/organizations/queries";
import { cn } from "@/lib/utils";

function primaryRole(roles: { role_name: string; scope_type: string }[]): string {
  const orgWide = roles.find((role) => role.scope_type === "organization");
  return (orgWide ?? roles[0])?.role_name ?? "Member";
}

export function OrgSwitcher({ collapsed = false }: { collapsed?: boolean }) {
  const navigate = useNavigate();
  const { organization } = useOrg();
  const organizations = useOrganizations();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Switch organization"
        className={cn(
          "flex w-full items-center gap-2.5 rounded-lg border border-sidebar-border bg-background/40 p-1.5 text-left transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
          collapsed && "justify-center border-transparent bg-transparent",
        )}
      >
        <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary/15 text-xs font-semibold text-primary">
          {organization.name.slice(0, 1).toUpperCase()}
        </span>
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium">{organization.name}</span>
              <span className="block truncate text-xs text-muted-foreground">
                {primaryRole(organization.my_roles)}
              </span>
            </span>
            <ChevronsUpDownIcon className="size-4 shrink-0 text-muted-foreground" />
          </>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>Organizations</DropdownMenuLabel>
        {(organizations.data ?? []).map((item) => (
          <DropdownMenuItem key={item.id} onSelect={() => void navigate(`/o/${item.slug}`)}>
            <span className="flex size-5 items-center justify-center rounded bg-muted text-[10px] font-semibold">
              {item.name.slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0 flex-1 truncate">{item.name}</span>
            {item.id === organization.id && <CheckIcon className="!text-primary" />}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void navigate("/onboarding")}>
          <PlusIcon /> Create organization
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
