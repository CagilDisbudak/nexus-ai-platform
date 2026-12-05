import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LaptopIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { Session } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative } from "@/lib/utils";

function describeAgent(userAgent: string): string {
  if (!userAgent) return "Unknown client";
  const browser = /Edg\//.test(userAgent)
    ? "Edge"
    : /Chrome\//.test(userAgent)
      ? "Chrome"
      : /Firefox\//.test(userAgent)
        ? "Firefox"
        : /Safari\//.test(userAgent)
          ? "Safari"
          : null;
  const os = /Mac OS X/.test(userAgent)
    ? "macOS"
    : /Windows/.test(userAgent)
      ? "Windows"
      : /Linux/.test(userAgent)
        ? "Linux"
        : null;
  return browser && os ? `${browser} on ${os}` : userAgent.slice(0, 60);
}

function ProfileCard() {
  const user = useAuthStore((state) => state.user);
  const setUser = useAuthStore((state) => state.setUser);
  const [name, setName] = useState(user?.display_name ?? "");
  const update = useMutation({
    mutationFn: () => api.updateMe({ display_name: name.trim() }),
    onSuccess: (updated) => {
      setUser(updated);
      toastSuccess("Profile updated");
    },
    onError: (error) => toastError(error),
  });
  const errors = isApiError(update.error) ? update.error.fieldErrors : {};

  return (
    <Card>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>Profile</CardTitle>
          <CardDescription>Your name is visible to members of your organizations.</CardDescription>
        </div>
      </CardHeader>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          update.mutate();
        }}
      >
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <FormField label="Display name" errors={errors.display_name}>
            {(props) => (
              <Input {...props} value={name} onChange={(event) => setName(event.target.value)} />
            )}
          </FormField>
          <FormField label="Email" hint="Email changes are not supported yet.">
            {(props) => <Input {...props} value={user?.email ?? ""} disabled readOnly />}
          </FormField>
        </CardContent>
        <CardFooter className="justify-end">
          <Button
            type="submit"
            disabled={update.isPending || !name.trim() || name.trim() === user?.display_name}
          >
            {update.isPending ? "Saving…" : "Save profile"}
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
}

function SessionsCard() {
  const queryClient = useQueryClient();
  const sessions = useQuery({ queryKey: queryKeys.sessions, queryFn: api.sessions });
  const [revoking, setRevoking] = useState<Session | null>(null);
  const revoke = useMutation({
    mutationFn: (session: Session) => api.revokeSession(session.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.sessions });
      toastSuccess("Session revoked");
    },
    onError: (error) => toastError(error),
  });

  return (
    <Card>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>Active sessions</CardTitle>
          <CardDescription>
            Devices signed in to your account. Revoking a session signs it out immediately.
          </CardDescription>
        </div>
      </CardHeader>
      <CardContent>
        {sessions.isPending ? (
          <TableSkeleton rows={3} columns={3} />
        ) : sessions.isError ? (
          <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />
        ) : (
          <ul className="divide-y rounded-lg border">
            {sessions.data.map((session) => (
              <li key={session.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <LaptopIcon className="size-4 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 text-sm font-medium">
                    {describeAgent(session.user_agent)}
                    {session.is_current && <Badge variant="success">This device</Badge>}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {session.ip_address ?? "Unknown IP"} · signed in{" "}
                    {formatRelative(session.created_at)} · active{" "}
                    {formatRelative(session.last_refreshed_at ?? session.created_at)} · expires{" "}
                    {formatDateTime(session.expires_at)}
                  </p>
                </div>
                {!session.is_current && (
                  <Button variant="outline" size="sm" onClick={() => setRevoking(session)}>
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title="Revoke this session?"
        description="The device will be signed out and its tokens rejected immediately."
        confirmLabel="Revoke session"
        destructive
        onConfirm={() => (revoking ? revoke.mutateAsync(revoking) : Promise.resolve())}
      />
    </Card>
  );
}

function PasswordCard() {
  const queryClient = useQueryClient();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [clientErrors, setClientErrors] = useState<Record<string, string[]>>({});
  const change = useMutation({
    mutationFn: () => api.changePassword({ current_password: current, new_password: next }),
    onSuccess: async ({ revoked_sessions }) => {
      setCurrent("");
      setNext("");
      setConfirm("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.sessions });
      toastSuccess(
        "Password changed",
        revoked_sessions === 1
          ? "1 other session was signed out."
          : `${revoked_sessions} other sessions were signed out.`,
      );
    },
    onError: (error) => {
      if (!isApiError(error) || Object.keys(error.fieldErrors).length === 0) toastError(error);
    },
  });
  const errors = { ...(isApiError(change.error) ? change.error.fieldErrors : {}), ...clientErrors };

  function submit(event: FormEvent) {
    event.preventDefault();
    const problems: Record<string, string[]> = {};
    if (!current) problems.current_password = ["Enter your current password."];
    if (next.length < 12) problems.new_password = ["Use at least 12 characters."];
    if (next !== confirm) problems.confirm = ["The passwords do not match."];
    setClientErrors(problems);
    if (Object.keys(problems).length === 0) change.mutate();
  }

  return (
    <Card>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>Change password</CardTitle>
          <CardDescription>Changing your password signs out every other session.</CardDescription>
        </div>
      </CardHeader>
      <form onSubmit={submit} noValidate>
        <CardContent className="grid gap-4 sm:grid-cols-3">
          <FormField label="Current password" errors={errors.current_password}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="current-password"
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
              />
            )}
          </FormField>
          <FormField label="New password" errors={errors.new_password}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="new-password"
                value={next}
                onChange={(e) => setNext(e.target.value)}
              />
            )}
          </FormField>
          <FormField label="Confirm new password" errors={errors.confirm}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
              />
            )}
          </FormField>
        </CardContent>
        <CardFooter className="justify-end">
          <Button type="submit" disabled={change.isPending}>
            {change.isPending ? "Updating…" : "Change password"}
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
}

export function SecurityPage() {
  return (
    <>
      <PageHeader title="Security" description="Manage your profile, sessions, and password." />
      <ProfileCard />
      <SessionsCard />
      <PasswordCard />
    </>
  );
}
