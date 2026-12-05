import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon, Building2Icon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";

import { Logo } from "@/components/brand/logo";
import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useOrganizations } from "@/features/organizations/queries";
import { api, queryKeys } from "@/lib/api/endpoints";
import { describeError, isApiError } from "@/lib/api/errors";
import { logout } from "@/lib/auth/actions";
import { useAuthStore } from "@/lib/auth/store";
import { SLUG_PATTERN, slugify } from "@/lib/utils";

export function OnboardingPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const user = useAuthStore((state) => state.user);
  const organizations = useOrganizations();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [clientErrors, setClientErrors] = useState<Record<string, string[]>>({});
  const create = useMutation({
    mutationFn: api.createOrganization,
    onSuccess: async (organization) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.organizations });
      void navigate(`/o/${organization.slug}`, { replace: true });
    },
  });

  const serverErrors = isApiError(create.error) ? create.error.fieldErrors : {};
  const errors = { ...serverErrors, ...clientErrors };
  const failure =
    create.error && Object.keys(serverErrors).length === 0 ? describeError(create.error) : null;
  const hasOrganizations = (organizations.data?.length ?? 0) > 0;
  const previewSlug = slug || slugify(name);

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (name.trim().length < 2) next.name = ["Use at least 2 characters."];
    if (slug && !SLUG_PATTERN.test(slug))
      next.slug = ["Use lowercase letters, numbers, and inner hyphens."];
    setClientErrors(next);
    if (Object.keys(next).length > 0) return;
    create.mutate({ name: name.trim(), ...(slug ? { slug } : {}) });
  }

  return (
    <div className="flex min-h-svh flex-col items-center justify-center px-4 py-10">
      <div className="w-full max-w-md space-y-6">
        <div className="flex items-center justify-between">
          <Logo />
          {hasOrganizations ? (
            <Button variant="ghost" size="sm" asChild>
              <Link to="/">
                <ArrowLeftIcon /> Back
              </Link>
            </Button>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void logout().finally(() => navigate("/login"))}
            >
              Sign out
            </Button>
          )}
        </div>
        <div className="rounded-xl border bg-card p-6 shadow-xs">
          <div className="mb-5 flex gap-3">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10">
              <Building2Icon className="size-5 text-primary" />
            </span>
            <div className="space-y-1">
              <h1 className="text-lg font-semibold tracking-tight">
                {hasOrganizations ? "Create another organization" : "Create your organization"}
              </h1>
              <p className="text-sm text-muted-foreground">
                {user ? `Welcome, ${user.display_name}. ` : ""}Organizations isolate workspaces,
                members, keys, and audit history. You become its administrator, and a Default
                workspace is created for you.
              </p>
            </div>
          </div>
          <form className="grid gap-4" onSubmit={submit} noValidate>
            {failure && (
              <Alert variant="destructive">
                <div>
                  <p className="font-medium">{failure.title}</p>
                  {failure.description && (
                    <p className="text-muted-foreground">{failure.description}</p>
                  )}
                </div>
              </Alert>
            )}
            <FormField label="Organization name" errors={errors.name}>
              {(props) => (
                <Input
                  {...props}
                  placeholder="Acme Financial"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  autoFocus
                />
              )}
            </FormField>
            <FormField
              label="URL slug (optional)"
              errors={errors.slug}
              hint={
                previewSlug
                  ? `Your organization will live at /o/${previewSlug}`
                  : "Derived from the name."
              }
            >
              {(props) => (
                <Input
                  {...props}
                  className="font-mono"
                  placeholder={slugify(name) || "acme-financial"}
                  value={slug}
                  onChange={(event) => setSlug(event.target.value.toLowerCase())}
                />
              )}
            </FormField>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? "Creating…" : "Create organization"}
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
