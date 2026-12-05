import { useEffect } from "react";
import { Navigate, Outlet, useLocation, useSearchParams } from "react-router";

import { FullPageLoader } from "@/components/common/states";
import { refreshAccessToken } from "@/lib/api/client";
import { safeNext } from "@/lib/auth/redirect";
import { useAuthStore } from "@/lib/auth/store";

/** Restores the session from the HttpOnly refresh cookie once, before rendering any route. */
export function AuthBootstrap() {
  const status = useAuthStore((state) => state.status);
  useEffect(() => {
    if (status === "unknown") void refreshAccessToken();
  }, [status]);
  if (status === "unknown") return <FullPageLoader label="Restoring your session" />;
  return <Outlet />;
}

export function RequireAuth() {
  const status = useAuthStore((state) => state.status);
  const location = useLocation();
  if (status !== "authenticated") {
    const next = `${location.pathname}${location.search}`;
    const target = next && next !== "/" ? `/login?next=${encodeURIComponent(next)}` : "/login";
    return <Navigate to={target} replace />;
  }
  return <Outlet />;
}

export function PublicOnlyRoute() {
  const status = useAuthStore((state) => state.status);
  const [params] = useSearchParams();
  if (status === "authenticated") return <Navigate to={safeNext(params.get("next"))} replace />;
  return <Outlet />;
}
