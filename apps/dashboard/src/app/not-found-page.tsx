import { CompassIcon } from "lucide-react";
import { Link, isRouteErrorResponse, useRouteError } from "react-router";

import { Logo } from "@/components/brand/logo";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";

export function NotFoundPage() {
  return (
    <div className="mx-auto flex min-h-svh max-w-lg flex-col justify-center gap-6 px-4">
      <Logo />
      <EmptyState
        icon={CompassIcon}
        title="Page not found"
        description="The page you are looking for does not exist or has moved."
        action={
          <Button asChild variant="outline">
            <Link to="/">Back to NexusAI</Link>
          </Button>
        }
      />
    </div>
  );
}

export function RouteErrorPage() {
  const error = useRouteError();
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFoundPage />;
  return (
    <div className="mx-auto flex min-h-svh max-w-lg flex-col justify-center gap-6 px-4">
      <Logo />
      <ErrorState error={error} onRetry={() => window.location.reload()} />
    </div>
  );
}
