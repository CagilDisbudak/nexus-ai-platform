import { useEffect, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router";

import { Logo } from "@/components/brand/logo";
import { CommandPalette } from "@/components/layout/command-palette";
import { Rail } from "@/components/layout/rail";
import { useNavigation } from "@/components/layout/shell-data";
import { StatusBar } from "@/components/layout/status-bar";
import { AreaLinks, SubNav } from "@/components/layout/sub-nav";
import { TopBar } from "@/components/layout/top-bar";
import { OrgSwitcher } from "@/components/layout/org-switcher";
import { UserMenu } from "@/components/layout/user-menu";
import { WorkspaceSwitcher } from "@/components/layout/workspace-switcher";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useI18n } from "@/lib/i18n";
import { useUiStore } from "@/lib/ui-store";

/**
 * Application frame (ADR-0045): an always-dark icon rail of areas, the active area's sub-navigation,
 * a sticky glass top bar, the page, and a status line. Small screens get every area in a sheet.
 */
export function AppShell() {
  const { areas, area, item } = useNavigation();
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { pathname } = useLocation();
  const { t } = useI18n();
  const scroller = useRef<HTMLElement>(null);

  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = 0;
  }, [pathname]);

  return (
    <div className="flex h-svh overflow-hidden">
      <Rail areas={areas} active={area} />
      {!collapsed && <SubNav area={area} />}

      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent side="left" className="flex w-80 flex-col gap-0 bg-sidebar p-0">
          <SheetTitle className="sr-only">{t("Navigation")}</SheetTitle>
          <div className="flex h-14 items-center px-4">
            <Logo />
          </div>
          <div className="space-y-1 px-3">
            <OrgSwitcher />
            <WorkspaceSwitcher />
          </div>
          <nav aria-label="Main" className="mt-4 flex-1 space-y-5 overflow-y-auto px-3 pb-4">
            {areas.map((entry) => (
              <div key={entry.key}>
                <p className="px-2.5 pb-1.5 font-mono text-[10.5px] tracking-[0.12em] text-muted-foreground uppercase">
                  {t(entry.title)}
                </p>
                <AreaLinks area={entry} onNavigate={() => setMobileOpen(false)} />
              </div>
            ))}
          </nav>
          <div className="border-t p-3 md:hidden">
            <UserMenu />
          </div>
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <main ref={scroller} className="relative flex-1 overflow-y-auto">
          <TopBar area={area} item={item} onOpenMenu={() => setMobileOpen(true)} />
          <div
            key={pathname}
            className="mx-auto w-full max-w-[1360px] nx-fade space-y-6 px-4 py-6 md:px-8 md:py-8"
          >
            <Outlet />
          </div>
        </main>
        <StatusBar />
      </div>
      <CommandPalette areas={areas} />
    </div>
  );
}
