import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ToggleLeftIcon } from "lucide-react";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useOrg } from "@/features/organizations/org-context";
import { useFeatureFlags } from "@/features/workflows/use-feature-flags";
import { type FeatureFlag, workflowKeys, workflowsApi } from "@/lib/api/workflows";
import { toastError, toastSuccess } from "@/lib/toast";

/** Organization-wide values and per-workspace overrides (ADR-0039). Changing them needs feature_flag:manage. */
export function FeatureFlagsPage() {
  const { organization, workspaces, can } = useOrg();
  const queryClient = useQueryClient();
  const flags = useFeatureFlags();
  const canManage = can("feature_flag:manage");
  const update = useMutation({
    mutationFn: (body: { key: string; enabled: boolean; workspace_id?: string }) =>
      workflowsApi.setFlag(organization.id, body),
    onSuccess: (flag) => {
      void queryClient.invalidateQueries({ queryKey: workflowKeys.flags(organization.id) });
      toastSuccess(`${flag.key} ${flag.enabled ? "turned on" : "turned off"}`);
    },
    onError: (error) => toastError(error),
  });

  function workspaceValue(flag: FeatureFlag, workspaceId: string): "inherit" | "on" | "off" {
    if (!(workspaceId in flag.workspace_overrides)) return "inherit";
    return flag.workspace_overrides[workspaceId] ? "on" : "off";
  }

  return (
    <>
      <PageHeader
        title="Feature flags"
        description="Turn modules and risky capabilities on or off for the organization, with optional per-workspace overrides. Changes are audited and reach every service within seconds."
      />
      <div className="mt-4">
        {flags.isPending ? (
          <TableSkeleton rows={4} columns={3} />
        ) : flags.isError ? (
          <ErrorState error={flags.error} onRetry={() => void flags.refetch()} />
        ) : flags.data.length === 0 ? (
          <EmptyState icon={ToggleLeftIcon} title="No feature flags" />
        ) : (
          <div className="rounded-xl border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Flag</TableHead>
                  <TableHead>Organization</TableHead>
                  {workspaces.map((workspace) => (
                    <TableHead key={workspace.id}>{workspace.name}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {flags.data.map((flag) => (
                  <TableRow key={flag.key}>
                    <TableCell>
                      <code className="text-sm">{flag.key}</code>
                      <p className="text-xs text-muted-foreground">{flag.description}</p>
                      <p className="text-xs text-muted-foreground">
                        Default: {flag.default ? "on" : "off"}
                      </p>
                    </TableCell>
                    <TableCell>
                      {canManage ? (
                        <label className="flex items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            checked={flag.enabled}
                            disabled={update.isPending}
                            onChange={(event) =>
                              update.mutate({ key: flag.key, enabled: event.target.checked })
                            }
                            aria-label={`${flag.key} for the organization`}
                          />
                          {flag.enabled ? "On" : "Off"}
                        </label>
                      ) : (
                        <Badge variant={flag.enabled ? "success" : "secondary"}>
                          {flag.enabled ? "On" : "Off"}
                        </Badge>
                      )}
                    </TableCell>
                    {workspaces.map((workspace) => {
                      const value = workspaceValue(flag, workspace.id);
                      return (
                        <TableCell key={workspace.id}>
                          {canManage ? (
                            <select
                              aria-label={`${flag.key} in ${workspace.name}`}
                              className="h-8 rounded-md border bg-transparent px-2 text-sm"
                              value={value}
                              disabled={update.isPending}
                              onChange={(event) => {
                                const next = event.target.value;
                                if (next === "inherit") return;
                                update.mutate({
                                  key: flag.key,
                                  enabled: next === "on",
                                  workspace_id: workspace.id,
                                });
                              }}
                            >
                              {value === "inherit" && <option value="inherit">Inherit</option>}
                              <option value="on">On</option>
                              <option value="off">Off</option>
                            </select>
                          ) : (
                            <span className="text-sm text-muted-foreground">{value}</span>
                          )}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
    </>
  );
}
