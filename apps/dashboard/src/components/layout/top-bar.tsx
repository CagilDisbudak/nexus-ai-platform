import {
  BellIcon,
  ChevronRightIcon,
  MenuIcon,
  MoonIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  SearchIcon,
  SunIcon,
} from "lucide-react";
import { Link } from "react-router";

import type { NavArea, NavItem } from "@/components/layout/nav-items";
import {
  PALETTE_SHORTCUT,
  usePendingApprovals,
  useSystemHealth,
} from "@/components/layout/shell-data";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useOrg } from "@/features/organizations/org-context";
import { useI18n } from "@/lib/i18n";
import { LOCALES, usePreferencesStore } from "@/lib/preferences";
import { useThemeStore } from "@/lib/theme";
import { useUiStore } from "@/lib/ui-store";
import { cn } from "@/lib/utils";

function Chevron({ className }: { className?: string }) {
  return (
    <ChevronRightIcon
      aria-hidden="true"
      className={cn("size-3.5 shrink-0 text-muted-foreground/60", className)}
    />
  );
}

function HealthPill() {
  const { t } = useI18n();
  const health = useSystemHealth();
  const status = health.isError ? "unreachable" : health.data?.status;
  if (!status) return null;
  const label =
    status === "up"
      ? t("All systems normal")
      : status === "degraded"
        ? t("Degraded")
        : status === "down"
          ? t("Outage")
          : t("Control plane unreachable");
  const tone =
    status === "up"
      ? "border-signal-line bg-signal-tint text-signal"
      : status === "degraded"
        ? "border-amber-line bg-amber-tint text-amber"
        : "border-red/30 bg-red-tint text-red";
  return (
    <span
      role="status"
      className={cn(
        "hidden h-8 items-center gap-2 rounded-full border px-3 text-xs font-medium xl:inline-flex",
        tone,
      )}
    >
      <span className="relative flex size-2">
        {status === "up" && (
          <span
            className="absolute inset-0 nx-ping rounded-full bg-signal-dot"
            aria-hidden="true"
          />
        )}
        <span
          className={cn(
            "relative size-2 rounded-full",
            status === "up"
              ? "bg-signal-dot"
              : status === "degraded"
                ? "bg-amber-dot"
                : "bg-red-dot",
          )}
        />
      </span>
      {label}
    </span>
  );
}

function ApprovalsBell() {
  const { t, number } = useI18n();
  const { orgPath } = useOrg();
  const approvals = usePendingApprovals();
  if (!approvals.enabled) return null;
  const pending = approvals.data?.count ?? 0;
  const label =
    pending > 0
      ? t("Pending approvals: {count}", { count: number(pending) })
      : t("No pending approvals");
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          to={orgPath("approvals")}
          aria-label={label}
          className="relative inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <BellIcon className="size-4" />
          {pending > 0 && (
            <span className="absolute top-1.5 right-1.5 size-2 rounded-full bg-amber-dot ring-2 ring-background" />
          )}
        </Link>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

function LocaleToggle() {
  const locale = usePreferencesStore((state) => state.locale);
  const setLocale = usePreferencesStore((state) => state.setLocale);
  const { t } = useI18n();
  return (
    <div
      role="radiogroup"
      aria-label={t("Language")}
      className="hidden h-8 items-center rounded-lg border bg-card p-0.5 sm:flex"
    >
      {LOCALES.map((item) => (
        <button
          key={item.value}
          type="button"
          role="radio"
          aria-checked={locale === item.value}
          lang={item.value}
          onClick={() => setLocale(item.value)}
          className={cn(
            "h-full rounded-md px-2 font-mono text-[11px] font-medium text-muted-foreground transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
            locale === item.value && "bg-primary text-primary-foreground",
          )}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}

function ThemeToggle() {
  const { theme, toggle } = useThemeStore();
  const { t } = useI18n();
  const label = theme === "dark" ? t("Switch to light mode") : t("Switch to dark mode");
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={label} onClick={toggle}>
          {theme === "dark" ? <SunIcon /> : <MoonIcon />}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}

/** Sticky glass header: breadcrumbs, search, live health, approvals, language, and theme. */
export function TopBar({
  area,
  item,
  onOpenMenu,
}: {
  area: NavArea | undefined;
  item: NavItem | undefined;
  onOpenMenu: () => void;
}) {
  const { t } = useI18n();
  const { organization, currentWorkspace } = useOrg();
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);
  const openPalette = useUiStore((state) => state.setPaletteOpen);
  const showItem = Boolean(item && item.label !== area?.title);

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/75 px-3 backdrop-blur-xl backdrop-saturate-150 md:px-5">
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={t("Open navigation")}
        onClick={onOpenMenu}
        className={cn(!collapsed && "lg:hidden")}
      >
        <MenuIcon />
      </Button>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={collapsed ? t("Show sidebar") : t("Hide sidebar")}
        onClick={toggleSidebar}
        className="hidden text-muted-foreground lg:inline-flex"
      >
        {collapsed ? <PanelLeftOpenIcon /> : <PanelLeftCloseIcon />}
      </Button>

      {/* Organization and workspace are in the sub-navigation; the bar repeats them only when wide. */}
      <ol aria-label={t("Breadcrumb")} className="flex min-w-0 items-center gap-1.5 text-[13px]">
        <li className="hidden min-w-0 items-center xl:flex">
          <span className="truncate text-muted-foreground">{organization.name}</span>
        </li>
        {currentWorkspace && (
          <li className="hidden min-w-0 items-center gap-1.5 xl:flex">
            <Chevron />
            <span className="truncate text-muted-foreground">{currentWorkspace.name}</span>
          </li>
        )}
        {area && (
          <li className="flex min-w-0 items-center gap-1.5">
            <Chevron className="hidden xl:block" />
            <span
              aria-current={showItem ? undefined : "page"}
              className={cn("truncate", showItem ? "text-muted-foreground" : "font-medium")}
            >
              {t(area.title)}
            </span>
          </li>
        )}
        {item && showItem && (
          <li className="hidden min-w-0 items-center gap-1.5 sm:flex">
            <Chevron />
            <span aria-current="page" className="truncate font-medium">
              {t(item.label)}
            </span>
          </li>
        )}
      </ol>

      <div className="ml-auto flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => openPalette(true)}
          className="group inline-flex h-8 items-center gap-2 rounded-lg border bg-card pr-1.5 pl-2.5 text-[13px] text-muted-foreground shadow-card transition-colors hover:border-line-strong hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <SearchIcon className="size-3.5" />
          <span className="hidden w-36 text-left xl:inline">{t("Search or jump to…")}</span>
          <kbd className="hidden rounded border bg-muted px-1.5 font-mono text-[10.5px] leading-[18px] whitespace-nowrap sm:inline">
            {PALETTE_SHORTCUT}
          </kbd>
        </button>
        <HealthPill />
        <ApprovalsBell />
        <LocaleToggle />
        <ThemeToggle />
      </div>
    </header>
  );
}
