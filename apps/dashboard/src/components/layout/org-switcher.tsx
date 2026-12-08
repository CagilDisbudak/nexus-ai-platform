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
import { useI18n } from "@/lib/i18n";

function primaryRole(roles: { role_name: string; scope_type: string }[]): string {
  const orgWide = roles.find((role) => role.scope_type === "organization");
  return (orgWide ?? roles[0])?.role_name ?? "Member";
}

export function OrgSwitcher() {
  const navigate = useNavigate();
  const { organization } = useOrg();
  const organizations = useOrganizations();
  const { t } = useI18n();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Switch organization"
        className="flex w-full items-center gap-2.5 rounded-lg border bg-card p-1.5 text-left shadow-card transition-colors hover:border-line-strong focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <span className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary text-xs font-semibold text-primary-foreground">
          {organization.name.slice(0, 1).toUpperCase()}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium">{organization.name}</span>
          <span className="block truncate text-[11.5px] text-muted-foreground">
            {t(primaryRole(organization.my_roles))}
          </span>
        </span>
        <ChevronsUpDownIcon className="size-3.5 shrink-0 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>{t("Organizations")}</DropdownMenuLabel>
        {(organizations.data ?? []).map((item) => (
          <DropdownMenuItem key={item.id} onSelect={() => void navigate(`/o/${item.slug}`)}>
            <span className="flex size-5 items-center justify-center rounded bg-muted text-[10px] font-semibold">
              {item.name.slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0 flex-1 truncate">{item.name}</span>
            {item.id === organization.id && <CheckIcon className="!text-signal" />}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void navigate("/onboarding")}>
          <PlusIcon /> {t("Create organization")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
