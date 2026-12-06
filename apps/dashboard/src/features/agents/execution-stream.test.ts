import { describe, expect, it, vi } from "vitest";

import {
  type StreamOpener,
  type TimelineEntry,
  followExecution,
  toTimelineEntry,
} from "@/features/agents/execution-stream";
import { ApiError } from "@/lib/api/errors";

const EXECUTION = "0193b7c2-0000-7000-8000-0000000000e1";

function sse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    }),
    { headers: { "Content-Type": "text/event-stream" } },
  );
}

function event(id: string, type: string, payload: Record<string, unknown>): string {
  const data = { execution_id: EXECUTION, created_at: "2026-12-06T10:00:00Z", ...payload };
  return `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify(data)}\n\n`;
}

describe("toTimelineEntry", () => {
  it("splits the execution and time from the payload", () => {
    expect(
      toTimelineEntry({
        id: "123456-7",
        event: "status",
        data: JSON.stringify({
          execution_id: EXECUTION,
          created_at: "2026-12-06T10:00:00Z",
          from: "QUEUED",
          to: "RUNNING",
        }),
      }),
    ).toEqual({
      id: "123456-7",
      type: "status",
      executionId: EXECUTION,
      createdAt: "2026-12-06T10:00:00Z",
      payload: { from: "QUEUED", to: "RUNNING" },
    });
  });

  it("ignores events without an id or with malformed data", () => {
    expect(toTimelineEntry({ event: "status", data: "{}" })).toBeNull();
    expect(toTimelineEntry({ id: "", event: "status", data: "{}" })).toBeNull();
    expect(toTimelineEntry({ id: "9-1", event: "status", data: "not json" })).toBeNull();
  });
});

describe("followExecution", () => {
  it("delivers events split across chunks, skips keep-alives, and stops at the end event", async () => {
    const received: TimelineEntry[] = [];
    const onEnd = vi.fn();
    const open = vi.fn<StreamOpener>(() =>
      Promise.resolve(
        sse([
          event("88-1", "created", { agent: "research", version: 1, task: "Refunds?" }).slice(
            0,
            30,
          ),
          event("88-1", "created", { agent: "research", version: 1, task: "Refunds?" }).slice(30),
          ": keep-alive\n\n",
          event("88-2", "status", { from: "QUEUED", to: "COMPLETED" }),
          'event: end\ndata: {"status": "COMPLETED"}\n\n',
          event("88-3", "status", { from: "x", to: "y" }),
        ]),
      ),
    );
    await followExecution({
      executionId: EXECUTION,
      signal: new AbortController().signal,
      onEvent: (entry) => received.push(entry),
      onEnd,
      open,
    });
    expect(received.map((entry) => [entry.id, entry.type])).toEqual([
      ["88-1", "created"],
      ["88-2", "status"],
    ]);
    expect(received[0]?.payload).toEqual({ agent: "research", version: 1, task: "Refunds?" });
    expect(onEnd).toHaveBeenCalledWith("COMPLETED");
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("reconnects after a dropped connection with the last opaque id, keeping arrival order", async () => {
    const received: string[] = [];
    const states: string[] = [];
    const responses = [
      // Ids are opaque: a later event may carry a "smaller-looking" id; order is arrival order.
      () =>
        Promise.resolve(
          sse([event("123456-42", "created", { agent: "a" }), event("123455-43", "status", {})]),
        ),
      () => Promise.reject(new TypeError("Failed to fetch")),
      () =>
        Promise.resolve(
          sse([
            event("123460-44", "final_answer", { content: "Done" }),
            "event: end\ndata: {}\n\n",
          ]),
        ),
    ];
    const open = vi.fn<StreamOpener>(() => {
      const next = responses.shift();
      if (!next) throw new Error("unexpected reconnect");
      return next();
    });
    const onEnd = vi.fn();
    await followExecution({
      executionId: EXECUTION,
      signal: new AbortController().signal,
      onEvent: (entry) => received.push(entry.id),
      onEnd,
      onConnectionChange: (state) => states.push(state),
      retryDelayMs: 1,
      open,
    });
    expect(received).toEqual(["123456-42", "123455-43", "123460-44"]);
    expect(open.mock.calls.map((call) => call[1])).toEqual([undefined, "123455-43", "123455-43"]);
    expect(states).toEqual(["connecting", "live", "reconnecting", "reconnecting", "live"]);
    expect(onEnd).toHaveBeenCalledWith(null);
  });

  it("does not retry client errors and gives up after repeated failures", async () => {
    const notFound = new ApiError({
      status: 404,
      code: "not_found",
      title: "Not found",
      detail: "",
    });
    await expect(
      followExecution({
        executionId: EXECUTION,
        signal: new AbortController().signal,
        onEvent: () => {},
        onEnd: () => {},
        open: () => Promise.reject(notFound),
      }),
    ).rejects.toBe(notFound);

    const open = vi.fn<StreamOpener>(() => Promise.reject(new TypeError("offline")));
    await expect(
      followExecution({
        executionId: EXECUTION,
        signal: new AbortController().signal,
        onEvent: () => {},
        onEnd: () => {},
        retryDelayMs: 1,
        maxRetries: 2,
        open,
      }),
    ).rejects.toThrow("offline");
    expect(open).toHaveBeenCalledTimes(3);
  });

  it("stops quietly when aborted", async () => {
    const controller = new AbortController();
    const open = vi.fn<StreamOpener>(() => {
      controller.abort();
      return Promise.reject(new DOMException("Aborted", "AbortError"));
    });
    const onEnd = vi.fn();
    await followExecution({
      executionId: EXECUTION,
      signal: controller.signal,
      onEvent: () => {},
      onEnd,
      open,
    });
    expect(onEnd).not.toHaveBeenCalled();
    expect(open).toHaveBeenCalledTimes(1);
  });
});
