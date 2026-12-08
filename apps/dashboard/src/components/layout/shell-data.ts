import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router";

import { buildNavigation, findActive } from "@/components/layout/nav-items";
import { useOrg } from "@/features/organizations/org-context";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import { useFeatureFlags } from "@/features/workflows/use-feature-flags";
import { api, queryKeys } from "@/lib/api/endpoints";
import { approvalKeys, approvalsApi } from "@/lib/api/approvals";
import { flagEnabled } from "@/lib/api/workflows";

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
/** Keyboard hint for the command palette. */
export const PALETTE_SHORTCUT = isMac ? "⌘K" : "Ctrl K";

/** Caller's permissions in the current workspace (organization-wide ones are in `org.can`). */
export function useWorkspacePermissions(): ReadonlySet<string> {
  const org = useOrg();
  const detail = useWorkspaceDetail(org.currentWorkspace?.id);
  const permissions = detail.data?.my_permissions;
  return useMemo(() => new Set(permissions ?? []), [permissions]);
}

/** Permission- and feature-flag-gated navigation plus the area and item owning the current path. */
export function useNavigation() {
  const org = useOrg();
  const permissions = useWorkspacePermissions();
  const flags = useFeatureFlags();
  const { pathname } = useLocation();
  const workspaceId = org.currentWorkspace?.id;
  const areas = useMemo(() => {
    const features = new Map(
      (flags.data ?? []).map((flag) => [flag.key, flagEnabled(flags.data, flag.key, workspaceId)]),
    );
    return buildNavigation(org, permissions, features);
  }, [org, permissions, flags.data, workspaceId]);
  return { areas, ...findActive(areas, pathname) };
}

/** Control plane health, shared by the top bar, status bar, and overview (one request). */
export function useSystemHealth() {
  return useQuery({
    queryKey: queryKeys.systemHealth,
    queryFn: api.systemHealth,
    refetchInterval: 30_000,
  });
}

export const PENDING_APPROVALS = { status: "pending", limit: 5 } as const;

/** Pending approval requests the caller may see; disabled without approval:read. */
export function usePendingApprovals() {
  const { organization, can } = useOrg();
  const permissions = useWorkspacePermissions();
  const enabled = can("approval:read") || permissions.has("approval:read");
  const query = useQuery({
    queryKey: approvalKeys.list(organization.id, PENDING_APPROVALS),
    queryFn: () => approvalsApi.list(organization.id, PENDING_APPROVALS),
    enabled,
    refetchInterval: 30_000,
  });
  return { ...query, enabled };
}

/** The current time, refreshed every `intervalMs` (for "checked 12 s ago" style labels). */
export function useNow(intervalMs = 1000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}
