import { Link } from "react-router";

import { LogoMark } from "@/components/brand/logo";
import type { NavArea } from "@/components/layout/nav-items";
import { usePendingApprovals } from "@/components/layout/shell-data";
import { UserMenu } from "@/components/layout/user-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

function RailLink({ area, active, badge }: { area: NavArea; active: boolean; badge?: boolean }) {
  const { t } = useI18n();
  const first = area.items[0];
  if (!first) return null;
  const title = t(area.title);
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          to={first.to}
          aria-label={title}
          aria-current={active ? "page" : undefined}
          className={cn(
            "group relative flex size-10 items-center justify-center rounded-xl text-rail-fg transition-colors duration-200 hover:bg-rail-hover hover:text-rail-active focus-visible:ring-2 focus-visible:ring-iris-dot focus-visible:outline-none",
            active && "bg-rail-chip text-rail-active",
          )}
        >
          <span
            aria-hidden="true"
            className={cn(
              "absolute top-1/2 -left-[11px] h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-[var(--p-signal)] transition-all duration-300",
              active ? "scale-y-100 opacity-100" : "scale-y-0 opacity-0",
            )}
          />
          <area.icon className="size-[18px]" strokeWidth={1.75} />
          {badge && (
            <span
              aria-hidden="true"
              className="absolute top-2 right-2 size-2 rounded-full bg-[var(--p-amber)] ring-2 ring-rail"
            />
          )}
        </Link>
      </TooltipTrigger>
      <TooltipContent side="right">{title}</TooltipContent>
    </Tooltip>
  );
}

/** The always-dark icon rail: one entry per area; the sub-navigation lists the active area's items. */
export function Rail({ areas, active }: { areas: NavArea[]; active: NavArea | undefined }) {
  const approvals = usePendingApprovals();
  const pending = (approvals.data?.count ?? 0) > 0;
  const home = areas[0]?.items[0]?.to ?? "/";
  const main = areas.filter((area) => area.key !== "settings");
  const settings = areas.find((area) => area.key === "settings");

  return (
    <aside className="hidden w-[60px] shrink-0 flex-col items-center border-r border-black/30 bg-rail py-3 md:flex">
      <Link
        to={home}
        aria-label="NexusAI"
        className="mb-4 rounded-[10px] focus-visible:ring-2 focus-visible:ring-iris-dot focus-visible:outline-none"
      >
        <LogoMark animated className="size-8" />
      </Link>
      <nav aria-label="Areas" className="flex flex-1 flex-col items-center gap-1.5">
        {main.map((area) => (
          <RailLink
            key={area.key}
            area={area}
            active={area.key === active?.key}
            badge={area.key === "governance" && pending}
          />
        ))}
        <span className="flex-1" />
        {settings && <RailLink area={settings} active={settings.key === active?.key} />}
      </nav>
      <div className="mt-3">
        <UserMenu variant="rail" />
      </div>
    </aside>
  );
}
