import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { __resetRefreshStateForTests } from "@/lib/api/client";
import { knowledgeApi } from "@/lib/api/knowledge";
import { useAuthStore } from "@/lib/auth/store";
import {
  jsonResponse,
  mockFetch,
  problemResponse,
  requestHeader,
  testUser,
  tokenResponse,
} from "@/test/utils";

const KB = "0193b7c2-0000-7000-8000-00000000c0de";
const UPLOAD = `/api/v1/knowledge/bases/${KB}/documents`;

describe("knowledgeApi uploads", () => {
  beforeEach(() => {
    __resetRefreshStateForTests();
    useAuthStore.setState({ status: "authenticated", accessToken: "expired", user: testUser });
  });
  afterEach(() => __resetRefreshStateForTests());

  it("sends multipart FormData without a JSON content type and re-sends it after a token refresh", async () => {
    const bodies: unknown[] = [];
    const fetchSpy = mockFetch((url, init) => {
      if (url === "/api/v1/auth/refresh") return jsonResponse(tokenResponse("fresh"));
      bodies.push(init.body);
      if (requestHeader(init, "Authorization") !== "Bearer fresh")
        return problemResponse(401, { code: "token_expired" });
      expect(requestHeader(init, "Content-Type")).toBeUndefined();
      return jsonResponse(
        { deduplicated: false, document: { id: "d" }, version: { id: "v" } },
        201,
      );
    });
    const file = new File(["# Policy"], "policy.md", { type: "text/markdown" });

    const result = await knowledgeApi.upload(KB, file, "  Refund policy ");

    expect(result.deduplicated).toBe(false);
    expect(fetchSpy.mock.calls.filter(([input]) => input === UPLOAD)).toHaveLength(2);
    const form = bodies[1] as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect(bodies[0]).toBe(form);
    expect((form.get("file") as File).name).toBe("policy.md");
    expect(form.get("title")).toBe("Refund policy");
  });

  it("serializes JSON bodies and query parameters as before", async () => {
    const fetchSpy = mockFetch(() => jsonResponse({ count: 0, results: [] }));
    useAuthStore.setState({ accessToken: "token" });
    await knowledgeApi.documents(KB, { status: "failed", search: "", offset: 25, limit: 25 });
    expect(fetchSpy.mock.calls[0]?.[0]).toBe(`${UPLOAD}?status=failed&offset=25&limit=25`);
    await knowledgeApi.updateBase(KB, { score_threshold: 0.4 });
    const init = fetchSpy.mock.calls[1]?.[1];
    expect(requestHeader(init, "Content-Type")).toBe("application/json");
    expect(init?.body).toBe('{"score_threshold":0.4}');
  });
});
