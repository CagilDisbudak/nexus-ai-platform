import {
  ArrowRightIcon,
  BotIcon,
  BoxesIcon,
  LibraryBigIcon,
  MessageSquareTextIcon,
  SearchIcon,
  StampIcon,
} from "lucide-react";
import { Link, Navigate, useParams } from "react-router";

import { ClassificationBadge } from "@/components/common/badges";
import { EmptyState } from "@/components/common/states";
import { PALETTE_SHORTCUT } from "@/components/layout/shell-data";
import { Button } from "@/components/ui/button";
import { useOrg } from "@/features/organizations/org-context";
import {
  ApprovalsCard,
  AuditCard,
  ExecutionsCard,
  HealthCard,
  KpiStrip,
  SetupCard,
  TrafficCard,
} from "@/features/overview/overview-cards";
import { type OverviewData, useOverviewData } from "@/features/overview/overview-data";
import { PlatformFlow } from "@/features/overview/platform-flow";
import type { Workspace } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";
import { type I18n, useI18n } from "@/lib/i18n";
import { useUiStore } from "@/lib/ui-store";

function greeting(hour: number): string {
  if (hour < 5) return "Good evening";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** One sentence built only from what the caller can see; facts still loading are left out. */
function summary(data: OverviewData, i18n: I18n): string {
  const { t, tp } = i18n;
  const parts: string[] = [];
  const status = data.health.isError ? "unreachable" : data.health.data?.status;
  if (status === "up") parts.push(t("Everything is running normally."));
  else if (status === "degraded") parts.push(t("Some services are degraded."));
  else if (status === "down") parts.push(t("A service is down."));
  else if (status === "unreachable") parts.push(t("The control plane cannot be reached."));
  const running = data.running.data?.count;
  if (data.access.agents && running !== undefined && running > 0)
    parts.push(tp(running, "One agent run is in progress.", "{count} agent runs are in progress."));
  const pending = data.approvals.data?.count;
  if (data.approvals.enabled && pending !== undefined)
    parts.push(
      pending === 0
        ? t("Nothing is waiting on you.")
        : tp(pending, "One decision is waiting on you.", "{count} decisions are waiting on you."),
    );
  return parts.join(" ");
}

function QuickLink({ to, icon: Icon, label }: { to: string; icon: typeof BotIcon; label: string }) {
  return (
    <Link
      to={to}
      className="inline-flex h-8 items-center gap-2 rounded-full border bg-card px-3 text-[12.5px] text-fg-2 shadow-card transition-[border-color,color,transform] duration-200 hover:-translate-y-px hover:border-line-strong hover:text-foreground"
    >
      <Icon className="size-3.5 text-muted-foreground" />
      {label}
    </Link>
  );
}

function Overview({ workspace }: { workspace: Workspace }) {
  const i18n = useI18n();
  const { t } = i18n;
  const { organization, orgPath } = useOrg();
  const user = useAuthStore((state) => state.user);
  const openPalette = useUiStore((state) => state.setPaletteOpen);
  const data = useOverviewData(workspace);
  const firstName = (user?.display_name || user?.email || "").trim().split(/\s+/)[0] ?? "";
  const ws = (suffix: string) => orgPath(`w/${workspace.slug}/${suffix}`);
  const pending = data.approvals.data?.count ?? 0;

  return (
    <>
      <header className="space-y-3">
        <div className="flex nx-rise flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <p className="truncate font-mono text-[11.5px] tracking-[0.06em] text-muted-foreground">
              {organization.name} / {workspace.name}
            </p>
            <ClassificationBadge
              value={workspace.data_classification}
              label={t(CLASSIFICATION_LABELS[workspace.data_classification])}
            />
          </div>
          {data.access.agents && (
            <Button asChild size="sm">
              <Link to={ws("agents")}>
                <BotIcon /> {t("Run an agent")}
              </Link>
            </Button>
          )}
        </div>
        <h1
          className="nx-rise text-[clamp(1.75rem,1.2rem+1.6vw,2.6rem)] leading-[1.1] font-semibold tracking-[-0.035em]"
          style={{ animationDelay: "60ms" }}
        >
          {firstName
            ? t("{greeting}, {name}.", {
                greeting: t(greeting(new Date().getHours())),
                name: firstName,
              })
            : `${t(greeting(new Date().getHours()))}.`}
        </h1>
        <p className="max-w-2xl nx-rise text-[15px] text-fg-2" style={{ animationDelay: "100ms" }}>
          {summary(data, i18n) ||
            workspace.description ||
            t("Here is what is happening in this workspace.")}
        </p>
      </header>

      <div className="nx-rise space-y-3" style={{ animationDelay: "140ms" }}>
        <button
          type="button"
          onClick={() => openPalette(true)}
          className="group flex h-14 w-full items-center gap-3 rounded-2xl border bg-card px-5 text-left shadow-card transition-[border-color,box-shadow] duration-200 hover:border-line-strong hover:shadow-pop focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <SearchIcon className="size-[18px] text-muted-foreground" />
          <span className="min-w-0 flex-1 truncate text-[15px] text-muted-foreground">
            {t("Jump to a page, switch workspace, or change a preference…")}
          </span>
          <kbd className="rounded-md border bg-muted px-2 font-mono text-[11px] leading-6 text-muted-foreground">
            {PALETTE_SHORTCUT}
          </kbd>
        </button>
        <div className="flex flex-wrap gap-2">
          {data.access.knowledge && (
            <QuickLink to={ws("knowledge")} icon={LibraryBigIcon} label={t("Ask your knowledge")} />
          )}
          {data.access.invoke && (
            <QuickLink
              to={ws("playground")}
              icon={MessageSquareTextIcon}
              label={t("Try a model")}
            />
          )}
          {data.approvals.enabled && pending > 0 && (
            <QuickLink to={orgPath("approvals")} icon={StampIcon} label={t("Review approvals")} />
          )}
          <QuickLink to={orgPath("workspaces")} icon={BoxesIcon} label={t("Manage workspaces")} />
        </div>
      </div>

      <PlatformFlow data={data} workspace={workspace} />
      <KpiStrip data={data} />

      <div className="grid gap-4 lg:grid-cols-3">
        <TrafficCard data={data} />
        <HealthCard data={data} />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <ExecutionsCard data={data} workspace={workspace} />
        <ApprovalsCard data={data} />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <AuditCard data={data} />
        <SetupCard data={data} />
      </div>
    </>
  );
}

export function OverviewPage() {
  const { workspaceSlug } = useParams();
  const org = useOrg();
  const { t } = useI18n();
  const workspace = org.workspaces.find((item) => item.slug === workspaceSlug);
  if (!workspace) {
    const first = org.workspaces[0];
    if (first) return <Navigate to={org.workspacePath(first)} replace />;
    return (
      <EmptyState
        icon={BoxesIcon}
        title={t("No accessible workspace")}
        description={t("Ask an Organization Administrator to grant you access to a workspace.")}
        action={
          <Button asChild variant="outline">
            <Link to={org.orgPath("workspaces")}>
              {t("Workspaces")} <ArrowRightIcon />
            </Link>
          </Button>
        }
      />
    );
  }
  return <Overview key={workspace.id} workspace={workspace} />;
}
