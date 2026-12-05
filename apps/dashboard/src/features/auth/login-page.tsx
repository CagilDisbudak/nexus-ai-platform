import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AuthLayout } from "@/features/auth/auth-layout";
import { api } from "@/lib/api/endpoints";
import { describeError, isApiError } from "@/lib/api/errors";
import { acceptTokens } from "@/lib/auth/actions";
import { safeNext } from "@/lib/auth/redirect";

export function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: api.login,
    onSuccess: (tokens) => {
      acceptTokens(tokens);
      void navigate(safeNext(params.get("next")), { replace: true });
    },
  });

  const fieldErrors = isApiError(login.error) ? login.error.fieldErrors : {};
  const failure =
    login.error && Object.keys(fieldErrors).length === 0 ? describeError(login.error) : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate({ email: email.trim(), password });
  }

  return (
    <AuthLayout
      title="Sign in to NexusAI"
      description="Use your organization account to continue."
      footer={
        <>
          New to NexusAI?{" "}
          <Link to="/register" className="font-medium text-primary hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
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
        <FormField label="Email" errors={fieldErrors.email}>
          {(props) => (
            <Input
              {...props}
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Password" errors={fieldErrors.password}>
          {(props) => (
            <Input
              {...props}
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          )}
        </FormField>
        <Button type="submit" disabled={login.isPending || !email || !password}>
          {login.isPending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </AuthLayout>
  );
}
