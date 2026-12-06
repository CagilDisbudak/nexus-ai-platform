import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  LogOutIcon,
  MailPlusIcon,
  MoreHorizontalIcon,
  PlusIcon,
  SearchIcon,
  ShieldPlusIcon,
  UserMinusIcon,
  UsersIcon,
  XIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { InvitationsPanel } from "@/features/invitations/invitations-panel";
import { InviteMemberDialog } from "@/features/invitations/invite-member-dialog";
import { AddMemberDialog } from "@/features/members/add-member-dialog";
import { AddRoleDialog } from "@/features/members/add-role-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { Member, MemberRoleAssignment } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatRelative } from "@/lib/utils";

const PAGE_SIZE = 25;

function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

function reportMembershipError(error: unknown) {
  if (isApiError(error) && error.code === "last_admin") {
    toastError(error, "An organization must keep at least one Organization Administrator");
    return;
  }
  toastError(error);
}

export function MembersPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { organization, workspaces, can } = useOrg();
  const currentUser = useAuthStore((state) => state.user);
  const [searchInput, setSearchInput] = useState("");
  const search = useDebounced(searchInput.trim());
  const [page, setPage] = useState({ search: "", offset: 0 });
  const offset = page.search === search ? page.offset : 0;
  const [adding, setAdding] = useState(false);
  const [inviting, setInviting] = useState(false);
  const [params, setParams] = useSearchParams();
  const [grantingFor, setGrantingFor] = useState<Member | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);
  const [revoking, setRevoking] = useState<{
    member: Member;
    assignment: MemberRoleAssignment;
  } | null>(null);
  const canManage = can("member:manage");
  const tab = canManage && params.get("tab") === "invitations" ? "invitations" : "members";

  const members = useQuery({
    queryKey: queryKeys.members(organization.id, search, offset),
    queryFn: () =>
      api.members(organization.id, { search: search || undefined, limit: PAGE_SIZE, offset }),
    placeholderData: keepPreviousData,
  });
  const roles = useQuery({ queryKey: queryKeys.roles, queryFn: api.roles, enabled: canManage });

  const invalidate = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.membersRoot(organization.id) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.organization(organization.id) }),
    ]);

  const removeMember = useMutation({
    mutationFn: (member: Member) => api.removeMember(organization.id, member.id),
    onSuccess: async (_, member) => {
      if (member.user.id === currentUser?.id) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.organizations });
        toastSuccess("You left the organization", organization.name);
        void navigate("/", { replace: true });
        return;
      }
      await invalidate();
      toastSuccess("Member removed", member.user.email);
    },
    onError: reportMembershipError,
  });
  const revokeAssignment = useMutation({
    mutationFn: (assignment: MemberRoleAssignment) =>
      api.deleteRoleAssignment(organization.id, assignment.id),
    onSuccess: async (_, assignment) => {
      await invalidate();
      toastSuccess("Role removed", assignment.role_name);
    },
    onError: reportMembershipError,
  });

  const total = members.data?.count ?? 0;
  const assignable = roles.data ?? [];

  return (
    <>
      <PageHeader
        title="Team members"
        description={`People in ${organization.name} and the roles that define what they can do.`}
        actions={
          canManage && (
            <>
              <Button variant="outline" onClick={() => setInviting(true)} disabled={!roles.data}>
                <MailPlusIcon /> Invite member
              </Button>
              <Button onClick={() => setAdding(true)} disabled={!roles.data}>
                <PlusIcon /> Add member
              </Button>
            </>
          )
        }
      />
      {canManage && (
        <div
          role="tablist"
          aria-label="Member views"
          className="inline-flex rounded-md border p-0.5"
        >
          {(
            [
              { value: "members", label: "Members" },
              { value: "invitations", label: "Invitations" },
            ] as const
          ).map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              aria-selected={tab === item.value}
              onClick={() =>
                setParams(item.value === "invitations" ? { tab: "invitations" } : {}, {
                  replace: true,
                })
              }
              className={cn(
                "rounded-[5px] px-3 py-1 text-sm transition-colors",
                tab === item.value
                  ? "bg-secondary font-medium text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
      {tab === "invitations" ? (
        <InvitationsPanel
          organizationId={organization.id}
          roles={assignable}
          workspaces={workspaces}
        />
      ) : (
        <>
          <div className="relative max-w-sm">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              aria-label="Search members"
              placeholder="Search by name or email"
              className="pl-8"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
            />
          </div>
          <Card className="overflow-hidden">
            {members.isPending ? (
              <TableSkeleton rows={6} columns={4} />
            ) : members.isError ? (
              <ErrorState
                error={members.error}
                onRetry={() => void members.refetch()}
                className="m-4"
              />
            ) : members.data.results.length === 0 ? (
              <EmptyState
                icon={UsersIcon}
                title={search ? "No members match your search" : "No members"}
                className="m-4 border-0"
              />
            ) : (
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Member</TableHead>
                    <TableHead>Roles</TableHead>
                    <TableHead>Joined</TableHead>
                    <TableHead className="w-12">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {members.data.results.map((member) => {
                    const isSelf = member.user.id === currentUser?.id;
                    return (
                      <TableRow key={member.id}>
                        <TableCell>
                          <div className="flex items-center gap-3">
                            <Avatar name={member.user.display_name || member.user.email} />
                            <div className="min-w-0">
                              <p className="truncate font-medium">
                                {member.user.display_name}
                                {isSelf && (
                                  <span className="ml-1.5 text-xs text-muted-foreground">
                                    (you)
                                  </span>
                                )}
                              </p>
                              <p className="truncate text-xs text-muted-foreground">
                                {member.user.email}
                              </p>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1.5">
                            {member.role_assignments.length === 0 && (
                              <span className="text-xs text-muted-foreground">
                                Baseline access only
                              </span>
                            )}
                            {member.role_assignments.map((assignment) => (
                              <Badge
                                key={assignment.id}
                                variant={assignment.role === "org_admin" ? "default" : "outline"}
                              >
                                {assignment.role_name}
                                <span className="font-normal text-muted-foreground">
                                  ·{" "}
                                  {assignment.workspace
                                    ? assignment.workspace.name
                                    : "organization"}
                                </span>
                                {canManage && (
                                  <button
                                    type="button"
                                    aria-label={`Remove ${assignment.role_name} from ${member.user.email}`}
                                    className="ml-0.5 rounded-sm opacity-60 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                                    onClick={() => setRevoking({ member, assignment })}
                                  >
                                    <XIcon />
                                  </button>
                                )}
                              </Badge>
                            ))}
                          </div>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-muted-foreground">
                          {formatRelative(member.joined_at)}
                        </TableCell>
                        <TableCell>
                          {(canManage || isSelf) && (
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button
                                  variant="ghost"
                                  size="icon-sm"
                                  aria-label={`Actions for ${member.user.email}`}
                                >
                                  <MoreHorizontalIcon />
                                </Button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end">
                                {canManage && (
                                  <DropdownMenuItem
                                    onSelect={() => setGrantingFor(member)}
                                    disabled={!roles.data}
                                  >
                                    <ShieldPlusIcon /> Grant role
                                  </DropdownMenuItem>
                                )}
                                {canManage && <DropdownMenuSeparator />}
                                <DropdownMenuItem
                                  variant="destructive"
                                  onSelect={() => setRemoving(member)}
                                >
                                  {isSelf ? <LogOutIcon /> : <UserMinusIcon />}
                                  {isSelf ? "Leave organization" : "Remove from organization"}
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          )}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
            {total > PAGE_SIZE && (
              <div className="flex items-center justify-between border-t px-4 py-2.5 text-xs text-muted-foreground">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={offset === 0}
                    onClick={() => setPage({ search, offset: Math.max(0, offset - PAGE_SIZE) })}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={offset + PAGE_SIZE >= total}
                    onClick={() => setPage({ search, offset: offset + PAGE_SIZE })}
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </Card>
        </>
      )}

      {adding && (
        <AddMemberDialog
          open
          onOpenChange={setAdding}
          organizationId={organization.id}
          roles={assignable}
          workspaces={workspaces}
        />
      )}
      <InviteMemberDialog
        open={inviting}
        onOpenChange={setInviting}
        organizationId={organization.id}
        roles={assignable}
        workspaces={workspaces}
      />
      {grantingFor && (
        <AddRoleDialog
          member={grantingFor}
          onOpenChange={(open) => !open && setGrantingFor(null)}
          organizationId={organization.id}
          roles={assignable}
          workspaces={workspaces}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={removing?.user.id === currentUser?.id ? "Leave organization?" : "Remove member?"}
        description={
          removing?.user.id === currentUser?.id
            ? `You will lose access to ${organization.name}. Your API keys in this organization are revoked.`
            : `${removing?.user.email ?? ""} loses all roles in ${organization.name}, and their API keys here are revoked.`
        }
        confirmLabel={removing?.user.id === currentUser?.id ? "Leave" : "Remove"}
        destructive
        onConfirm={() => (removing ? removeMember.mutateAsync(removing) : Promise.resolve())}
      />
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title="Remove role?"
        description={
          revoking
            ? `${revoking.member.user.email} will lose ${revoking.assignment.role_name} (${revoking.assignment.workspace?.name ?? "organization-wide"}).`
            : ""
        }
        confirmLabel="Remove role"
        destructive
        onConfirm={() =>
          revoking ? revokeAssignment.mutateAsync(revoking.assignment) : Promise.resolve()
        }
      />
    </>
  );
}
