import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { __resetRefreshStateForTests, apiRequest, toRequestPath } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useAuthStore } from "@/lib/auth/store";
import {
  jsonResponse,
  mockFetch,
  problemResponse,
  requestHeader,
  testUser,
  tokenResponse,
  urlOf,
} from "@/test/utils";

const ORGS = "/api/v1/organizations";
const REFRESH = "/api/v1/auth/refresh";

function delayed<T>(value: T, ms = 20): Promise<T> {
  return new Promise((resolve) => setTimeout(() => resolve(value), ms));
}

describe("apiRequest", () => {
  beforeEach(() => {
    __resetRefreshStateForTests();
    useAuthStore.setState({
      status: "authenticated",
      accessToken: "expired-token",
      user: testUser,
    });
  });
  afterEach(() => {
    __resetRefreshStateForTests();
  });

  it("performs a single refresh for concurrent 401 responses and retries each request once", async () => {
    const fetchSpy = mockFetch((url, init) => {
      if (url === REFRESH) return delayed(jsonResponse(tokenResponse("fresh-token")));
      const auth = requestHeader(init, "Authorization");
      return auth === "Bearer fresh-token"
        ? jsonResponse([{ id: url }])
        : problemResponse(401, { code: "token_expired", detail: "Token has expired." });
    });

    const results = await Promise.all([
      apiRequest<unknown[]>(`${ORGS}?a=1`),
      apiRequest<unknown[]>(`${ORGS}?a=2`),
      apiRequest<unknown[]>(`${ORGS}?a=3`),
    ]);

    expect(results).toHaveLength(3);
    const calls = fetchSpy.mock.calls.map(([input]) => urlOf(input));
    expect(calls.filter((url) => url === REFRESH)).toHaveLength(1);
    expect(calls.filter((url) => url.startsWith(ORGS))).toHaveLength(6);
    expect(useAuthStore.getState().accessToken).toBe("fresh-token");
  });

  it("retries only once when the refreshed token is also rejected", async () => {
    const fetchSpy = mockFetch((url) =>
      url === REFRESH
        ? jsonResponse(tokenResponse("fresh-token"))
        : problemResponse(401, {
            code: "session_revoked",
            detail: "The session is no longer valid.",
          }),
    );

    await expect(apiRequest(ORGS)).rejects.toMatchObject({ status: 401, code: "session_revoked" });

    const calls = fetchSpy.mock.calls.map(([input]) => urlOf(input));
    expect(calls).toEqual([ORGS, REFRESH, ORGS]);
    expect(useAuthStore.getState().status).toBe("anonymous");
  });

  it("clears the session when the refresh token is rejected", async () => {
    mockFetch((url) =>
      url === REFRESH
        ? problemResponse(401, { code: "session_revoked" })
        : problemResponse(401, { code: "token_expired" }),
    );

    await expect(apiRequest(ORGS)).rejects.toBeInstanceOf(ApiError);
    expect(useAuthStore.getState()).toMatchObject({
      status: "anonymous",
      accessToken: null,
      user: null,
    });
  });

  it("does not attempt a refresh for unauthenticated requests", async () => {
    const fetchSpy = mockFetch(() => problemResponse(401, { code: "authentication_failed" }));
    await expect(
      apiRequest("/api/v1/auth/login", { method: "POST", body: {}, auth: false }),
    ).rejects.toMatchObject({
      status: 401,
    });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("parses problem details into a typed error", async () => {
    mockFetch(() =>
      problemResponse(400, {
        code: "validation_error",
        title: "Validation failed",
        detail: "One or more fields are invalid.",
        correlation_id: "corr-42",
        errors: [
          { field: "slug", code: "invalid", message: "Use lowercase letters." },
          { code: "invalid", message: "General problem." },
        ],
      }),
    );

    const error = await apiRequest(ORGS, { method: "POST", body: { name: "x" } }).catch(
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.code).toBe("validation_error");
    expect(apiError.correlationId).toBe("corr-42");
    expect(apiError.fieldErrors).toEqual({ slug: ["Use lowercase letters."] });
    expect(apiError.generalErrors).toEqual(["General problem."]);
  });

  it("sends JSON, the bearer token, and a request ID", async () => {
    const fetchSpy = mockFetch(() => jsonResponse({ id: "1" }, 201));
    await apiRequest(ORGS, { method: "POST", body: { name: "Acme" } });
    const [, init] = fetchSpy.mock.calls[0] ?? [];
    expect(requestHeader(init, "Authorization")).toBe("Bearer expired-token");
    expect(requestHeader(init, "Content-Type")).toBe("application/json");
    expect(requestHeader(init, "X-Request-ID")).toMatch(/^[0-9a-f-]{16,}$/);
    expect(init?.body).toBe(JSON.stringify({ name: "Acme" }));
    expect(init?.credentials).toBe("same-origin");
  });

  it("maps network failures to a network_error ApiError", async () => {
    mockFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    await expect(apiRequest(ORGS)).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204 responses", async () => {
    mockFetch(() => new Response(null, { status: 204 }));
    await expect(apiRequest(ORGS, { method: "DELETE" })).resolves.toBeUndefined();
  });
});

describe("toRequestPath", () => {
  it("keeps relative paths and strips the origin of absolute pagination URLs", () => {
    expect(toRequestPath("/api/v1/organizations")).toBe("/api/v1/organizations");
    expect(
      toRequestPath(
        "http://localhost:8300/api/v1/organizations/x/audit-events?cursor=abc&limit=50",
      ),
    ).toBe("/api/v1/organizations/x/audit-events?cursor=abc&limit=50");
  });
});
