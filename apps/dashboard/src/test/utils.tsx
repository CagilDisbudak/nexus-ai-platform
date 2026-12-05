import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type * as React from "react";
import { createMemoryRouter, type RouteObject, useLocation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import type { TokenResponse, User } from "@/lib/api/types";

export const testUser: User = {
  id: "0193b7c2-5d1e-7c4a-9f0e-6a2b8c9d0e1f",
  email: "ada@example.com",
  display_name: "Ada Lovelace",
  created_at: "2026-12-05T10:00:00Z",
  is_platform_admin: false,
};

export function tokenResponse(accessToken: string): TokenResponse {
  return {
    token_type: "Bearer",
    access_token: accessToken,
    expires_in: 600,
    access_token_expires_at: "2026-12-05T10:10:00Z",
    refresh_token_expires_at: "2026-12-12T10:00:00Z",
    user: testUser,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function problemResponse(
  status: number,
  problem: {
    code: string;
    title?: string;
    detail?: string;
    correlation_id?: string;
    errors?: unknown[];
    /** Problem-type-specific members, e.g. `route` or `exclusions`. */
    [member: string]: unknown;
  },
): Response {
  return new Response(JSON.stringify({ status, title: "Request failed", ...problem }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });
}

export type FetchHandler = (url: string, init: RequestInit) => Response | Promise<Response>;

export function urlOf(input: RequestInfo | URL | undefined): string {
  if (input === undefined) return "";
  if (typeof input === "string") return input;
  return input instanceof URL ? input.toString() : input.url;
}

export function jsonBody(init: RequestInit | undefined): unknown {
  return typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
}

/** Replace global fetch with a handler; returns the spy for call assertions. */
export function mockFetch(handler: FetchHandler) {
  const spy = vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
    Promise.resolve(handler(urlOf(input), init ?? {})),
  );
  vi.stubGlobal("fetch", spy);
  return spy;
}

export function requestHeader(init: RequestInit | undefined, name: string): string | undefined {
  const headers = (init?.headers ?? {}) as Record<string, string>;
  return headers[name];
}

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

export function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>;
}

export function renderRoutes(routes: RouteObject[], initialPath: string) {
  const router = createMemoryRouter(routes, { initialEntries: [initialPath] });
  const queryClient = createTestQueryClient();
  return {
    router,
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>
          <RouterProvider router={router} />
        </TooltipProvider>
      </QueryClientProvider>,
    ),
  };
}

export function renderWithQuery(ui: React.ReactElement) {
  const queryClient = createTestQueryClient();
  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>{ui}</TooltipProvider>
      </QueryClientProvider>,
    ),
  };
}
