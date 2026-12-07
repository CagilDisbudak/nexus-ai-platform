import { MenuIcon, PanelLeftCloseIcon, PanelLeftOpenIcon } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";

import { Logo } from "@/components/brand/logo";
import { buildNavigation } from "@/components/layout/nav-items";
import { OrgSwitcher } from "@/components/layout/org-switcher";
import { UserMenu } from "@/components/layout/user-menu";
import { WorkspaceSwitcher } from "@/components/layout/workspace-switcher";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useOrg } from "@/features/organizations/org-context";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import { useUiStore } from "@/lib/ui-store";
import { cn } from "@/lib/utils";
import { flagEnabled } from "@/lib/api/workflows";
import { useFeatureFlags } from "@/features/workflows/use-feature-flags";

function SidebarContent({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  const org = useOrg();
  const workspaceDetail = useWorkspaceDetail(org.currentWorkspace?.id);
  const flags = useFeatureFlags();
  const workspaceId = org.currentWorkspace?.id;
  const features = new Map(
    (flags.data ?? []).map((flag) => [flag.key, flagEnabled(flags.data, flag.key, workspaceId)]),
  );
  const sections = buildNavigation(
    org,
    new Set(workspaceDetail.data?.my_permissions ?? []),
    features,
  );
  return (
    <div className="flex h-full flex-col gap-3 p-3">
      <div className={cn("flex h-9 items-center px-1.5", collapsed && "justify-center px-0")}>
        <Logo collapsed={collapsed} />
      </div>
      <OrgSwitcher collapsed={collapsed} />
      <WorkspaceSwitcher collapsed={collapsed} />
      <nav aria-label="Main" className="-mx-1 flex-1 space-y-4 overflow-y-auto px-1 pt-1">
        {sections.map((section) => (
          <div key={section.title} className="space-y-0.5">
            {!collapsed && (
              <p className="px-2 pb-1 text-[11px] font-medium tracking-wide text-muted-foreground/80 uppercase">
                {section.title}
              </p>
            )}
            {section.items.map((item) => {
              const link = (
                <NavLink
                  key={item.label}
                  to={item.to}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-sidebar-foreground transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                      isActive && "bg-sidebar-accent font-medium text-foreground",
                      collapsed && "justify-center px-0",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <item.icon
                        className={cn(
                          "size-4 shrink-0",
                          isActive ? "text-primary" : "text-muted-foreground",
                        )}
                      />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </>
                  )}
                </NavLink>
              );
              return collapsed ? (
                <Tooltip key={item.label}>
                  <TooltipTrigger asChild>{link}</TooltipTrigger>
                  <TooltipContent side="right">{item.label}</TooltipContent>
                </Tooltip>
              ) : (
                link
              );
            })}
          </div>
        ))}
      </nav>
      <div className="border-t border-sidebar-border pt-3">
        <UserMenu collapsed={collapsed} />
      </div>
    </div>
  );
}

export function AppShell() {
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const { organization, currentWorkspace } = useOrg();

  return (
    <div className="flex h-svh overflow-hidden">
      <aside
        className={cn(
          "relative hidden shrink-0 border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:block",
          collapsed ? "w-16" : "w-64",
        )}
      >
        <SidebarContent collapsed={collapsed} />
        <Button
          variant="outline"
          size="icon-sm"
          onClick={toggleSidebar}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="absolute top-4 -right-4 z-10 size-7 rounded-full bg-background"
        >
          {collapsed ? <PanelLeftOpenIcon /> : <PanelLeftCloseIcon />}
        </Button>
      </aside>

      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent side="left" className="w-72 bg-sidebar p-0">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <SidebarContent collapsed={false} onNavigate={() => setMobileOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 items-center gap-3 border-b px-4 md:hidden">
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Open navigation"
            onClick={() => setMobileOpen(true)}
          >
            <MenuIcon />
          </Button>
          <span className="truncate text-sm font-medium">
            {organization.name}
            {currentWorkspace && (
              <span className="text-muted-foreground"> / {currentWorkspace.name}</span>
            )}
          </span>
        </header>
        <main className="flex-1 overflow-y-auto" key={location.pathname}>
          <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-8 md:py-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
