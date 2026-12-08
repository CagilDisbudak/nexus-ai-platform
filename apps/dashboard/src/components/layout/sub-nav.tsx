import { NavLink } from "react-router";

import { Wordmark } from "@/components/brand/logo";
import type { NavArea } from "@/components/layout/nav-items";
import { OrgSwitcher } from "@/components/layout/org-switcher";
import { usePendingApprovals, useSystemHealth } from "@/components/layout/shell-data";
import { WorkspaceSwitcher } from "@/components/layout/workspace-switcher";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Item links of one area; used by the sub-navigation and by the mobile sheet. */
export function AreaLinks({ area, onNavigate }: { area: NavArea; onNavigate?: () => void }) {
  const { t, number } = useI18n();
  const approvals = usePendingApprovals();
  const pending = approvals.data?.count ?? 0;
  return (
    <ul className="space-y-0.5">
      {area.items.map((item) => (
        <li key={item.to}>
          <NavLink
            to={item.to}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                "group relative flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[13px] text-sidebar-foreground transition-colors duration-150 hover:bg-sidebar-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                isActive && "bg-card font-medium text-foreground shadow-card ring-1 ring-border",
              )
            }
          >
            {({ isActive }) => (
              <>
                <item.icon
                  className={cn(
                    "size-4 shrink-0 transition-colors",
                    isActive ? "text-foreground" : "text-muted-foreground group-hover:text-fg-2",
                  )}
                  strokeWidth={1.75}
                />
                <span className="min-w-0 flex-1 truncate">{t(item.label)}</span>
                {item.label === "Approvals" && pending > 0 && (
                  <span className="rounded-full bg-amber-tint px-1.5 font-mono text-[10.5px] leading-[18px] font-medium text-amber">
                    {number(pending)}
                  </span>
                )}
              </>
            )}
          </NavLink>
        </li>
      ))}
    </ul>
  );
}

/** Contextual sub-navigation: brand, organization and workspace, then the active area's items. */
export function SubNav({ area }: { area: NavArea | undefined }) {
  const { t } = useI18n();
  const health = useSystemHealth();
  return (
    <aside className="hidden w-[236px] shrink-0 flex-col border-r bg-sidebar lg:flex">
      <div className="flex h-14 items-center gap-2 px-4">
        <Wordmark />
        {health.data && (
          <span className="rounded-md border bg-card px-1.5 py-px font-mono text-[10.5px] text-muted-foreground">
            v{health.data.version}
          </span>
        )}
      </div>
      <div className="space-y-1 px-3">
        <OrgSwitcher />
        <WorkspaceSwitcher />
      </div>
      <nav aria-label="Main" className="mt-5 flex-1 overflow-y-auto px-3 pb-4">
        {area && (
          <div key={area.key} className="nx-fade">
            <p className="px-2.5 pb-2 font-mono text-[10.5px] font-medium tracking-[0.12em] text-muted-foreground uppercase">
              {t(area.title)}
            </p>
            <AreaLinks area={area} />
          </div>
        )}
      </nav>
    </aside>
  );
}
