import { useQuery } from "@tanstack/react-query";
import { CheckIcon, ShieldCheckIcon } from "lucide-react";
import { Fragment } from "react";

import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useOrg } from "@/features/organizations/org-context";
import { api, queryKeys } from "@/lib/api/endpoints";
import type { Permission } from "@/lib/api/types";

const ROLE_ORDER = [
  "org_admin",
  "developer",
  "ai_engineer",
  "operator",
  "security_reviewer",
  "auditor",
  "viewer",
  "platform_admin",
];

export function RolesPage() {
  const { organization } = useOrg();
  const roles = useQuery({ queryKey: queryKeys.roles, queryFn: api.roles });
  const permissions = useQuery({ queryKey: queryKeys.permissions, queryFn: api.permissions });

  const myRoleKeys = new Set(organization.my_roles.map((role) => role.role));
  const sortedRoles = [...(roles.data ?? [])].sort(
    (a, b) => ROLE_ORDER.indexOf(a.key) - ROLE_ORDER.indexOf(b.key),
  );
  const byCategory = new Map<string, Permission[]>();
  for (const permission of permissions.data ?? []) {
    const list = byCategory.get(permission.category) ?? [];
    list.push(permission);
    byCategory.set(permission.category, list);
  }
  const failure = roles.error ?? permissions.error;

  return (
    <>
      <PageHeader
        title="Roles & permissions"
        description="System roles map to granular resource:action permissions. Assign roles organization-wide or per workspace on the Team members page."
      />
      {failure ? (
        <ErrorState
          error={failure}
          onRetry={() => {
            void roles.refetch();
            void permissions.refetch();
          }}
        />
      ) : roles.isPending || permissions.isPending ? (
        <Card>
          <TableSkeleton rows={8} columns={6} />
        </Card>
      ) : sortedRoles.length === 0 ? (
        <EmptyState icon={ShieldCheckIcon} title="No roles defined" />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {sortedRoles.map((role) => (
              <Card key={role.key} className="p-4">
                <div className="mb-1 flex items-center justify-between gap-2">
                  <p className="font-medium">{role.name}</p>
                  {myRoleKeys.has(role.key) ? (
                    <Badge>Your role</Badge>
                  ) : (
                    role.scope_level === "platform" && <Badge variant="secondary">Platform</Badge>
                  )}
                </div>
                <Mono>{role.key}</Mono>
                <p className="mt-2 text-xs text-muted-foreground">{role.description}</p>
                <p className="mt-2 text-xs text-muted-foreground">
                  {role.permissions.length} permissions
                </p>
              </Card>
            ))}
          </div>
          <Card className="overflow-hidden">
            <CardHeader>
              <div className="space-y-1">
                <CardTitle>Permission matrix</CardTitle>
                <CardDescription>
                  Workspace-level permissions also apply per workspace when a role is assigned to a
                  single workspace.
                </CardDescription>
              </div>
            </CardHeader>
            <CardContent className="px-0 pb-0">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-y bg-muted/30">
                      <th className="sticky left-0 bg-card px-4 py-2 text-left text-xs font-medium text-muted-foreground">
                        Permission
                      </th>
                      {sortedRoles.map((role) => (
                        <th
                          key={role.key}
                          className="px-3 py-2 text-center text-xs font-medium whitespace-nowrap text-muted-foreground"
                        >
                          {role.name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {[...byCategory.entries()].map(([category, items]) => (
                      <Fragment key={category}>
                        <tr>
                          <td
                            colSpan={sortedRoles.length + 1}
                            className="px-4 pt-4 pb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase"
                          >
                            {category.replace("_", " ")}
                          </td>
                        </tr>
                        {items.map((permission) => (
                          <tr
                            key={permission.code}
                            className="border-b last:border-0 hover:bg-muted/30"
                          >
                            <td className="sticky left-0 bg-card px-4 py-2">
                              <Tooltip>
                                <TooltipTrigger asChild>
                                  <code className="cursor-help font-mono text-[12px]">
                                    {permission.code}
                                  </code>
                                </TooltipTrigger>
                                <TooltipContent>
                                  {permission.description} · {permission.scope_level} level
                                  {permission.grantable_to_api_keys
                                    ? ""
                                    : " · not grantable to API keys"}
                                </TooltipContent>
                              </Tooltip>
                            </td>
                            {sortedRoles.map((role) => (
                              <td key={role.key} className="px-3 py-2 text-center">
                                {role.permissions.includes(permission.code) ? (
                                  <CheckIcon
                                    className="mx-auto size-4 text-primary"
                                    aria-label="Granted"
                                  />
                                ) : (
                                  <span
                                    className="text-muted-foreground/40"
                                    aria-label="Not granted"
                                  >
                                    ·
                                  </span>
                                )}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </>
  );
}
