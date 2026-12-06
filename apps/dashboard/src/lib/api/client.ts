import { ApiError, networkError, parseProblem } from "@/lib/api/errors";
import type { TokenResponse } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { newRequestId } from "@/lib/utils";

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  /** JSON-serializable value, or `FormData` for multipart uploads. */
  body?: unknown;
  signal?: AbortSignal;
  /** Attach the access token and refresh it once on 401 (default true). */
  auth?: boolean;
  /** Accept header (default application/json); streaming endpoints use text/event-stream. */
  accept?: string;
  /** Extra request headers, e.g. `Idempotency-Key` or `Last-Event-ID`. */
  headers?: Record<string, string>;
}

/** Accepts API paths and absolute pagination URLs returned by the API (same origin). */
export function toRequestPath(pathOrUrl: string): string {
  if (/^https?:\/\//i.test(pathOrUrl)) {
    const url = new URL(pathOrUrl);
    return `${url.pathname}${url.search}`;
  }
  return pathOrUrl;
}

async function send(
  path: string,
  options: RequestOptions,
  token: string | null,
): Promise<Response> {
  const headers: Record<string, string> = {
    ...options.headers,
    Accept: options.accept ?? "application/json",
    "X-Request-ID": newRequestId(),
  };
  // FormData (file uploads) is sent as-is so the browser sets the multipart boundary; the body can be
  // re-sent unchanged after a token refresh.
  const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (options.body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (isForm) body = options.body as FormData;
  else if (options.body !== undefined) body = JSON.stringify(options.body);
  try {
    return await fetch(toRequestPath(path), {
      method: options.method ?? "GET",
      headers,
      body,
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw networkError(cause);
  }
}

let refreshInFlight: Promise<string | null> | null = null;

/**
 * Exchange the HttpOnly refresh cookie for a new access token. Concurrent callers share one request
 * (single flight), so a burst of 401 responses triggers exactly one rotation.
 */
export function refreshAccessToken(): Promise<string | null> {
  refreshInFlight ??= performRefresh().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

async function performRefresh(): Promise<string | null> {
  let response: Response;
  try {
    response = await send("/api/v1/auth/refresh", { method: "POST", body: {} }, null);
  } catch {
    useAuthStore.getState().clear();
    return null;
  }
  if (!response.ok) {
    useAuthStore.getState().clear();
    return null;
  }
  const tokens = (await response.json()) as TokenResponse;
  useAuthStore.getState().setSession(tokens.access_token, tokens.user);
  return tokens.access_token;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const useAuth = options.auth ?? true;
  let response = await send(path, options, useAuth ? useAuthStore.getState().accessToken : null);

  if (response.status === 401 && useAuth) {
    const token = await refreshAccessToken();
    if (token === null) throw await parseProblem(response);
    response = await send(path, options, token);
    if (response.status === 401) {
      // The new token was rejected as well (for example the session was revoked meanwhile).
      useAuthStore.getState().clear();
    }
  }

  if (!response.ok) throw await parseProblem(response);
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get("Content-Type") ?? "";
  return (contentType.includes("json") ? await response.json() : undefined) as T;
}

/**
 * Like `apiRequest`, but returns the successful raw `Response` so callers can read a streaming body
 * (Server-Sent Events over POST, which `EventSource` cannot do). Errors still become `ApiError`s.
 */
export async function apiStream(path: string, options: RequestOptions = {}): Promise<Response> {
  let response = await send(path, options, useAuthStore.getState().accessToken);
  if (response.status === 401) {
    const token = await refreshAccessToken();
    if (token === null) throw await parseProblem(response);
    response = await send(path, options, token);
    if (response.status === 401) useAuthStore.getState().clear();
  }
  if (!response.ok) throw await parseProblem(response);
  return response;
}

/** Test-only hook to reset module state between tests. */
export function __resetRefreshStateForTests(): void {
  refreshInFlight = null;
}

export { ApiError };
