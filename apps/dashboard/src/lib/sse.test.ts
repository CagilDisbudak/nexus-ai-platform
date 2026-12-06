import { describe, expect, it } from "vitest";

import { readSse, SseParser } from "@/lib/sse";

function streamOf(chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
      }
      controller.close();
    },
  });
}

async function collect(stream: ReadableStream<Uint8Array>, signal?: AbortSignal) {
  const events = [];
  for await (const event of readSse(stream, signal)) events.push(event);
  return events;
}

describe("SseParser", () => {
  it("reassembles events whose lines are split across chunks", () => {
    const parser = new SseParser();
    expect(parser.push("event: nexus.ro")).toEqual([]);
    expect(parser.push('ute\ndata: {"model":')).toEqual([]);
    expect(parser.push('"echo"}\n')).toEqual([]);
    expect(parser.push("\n")).toEqual([{ event: "nexus.route", data: '{"model":"echo"}' }]);
  });

  it("returns every event completed by one chunk, in order", () => {
    const parser = new SseParser();
    const events = parser.push(
      'data: {"n":1}\n\nevent: nexus.usage\ndata: {"n":2}\n\ndata: [DONE]\n\n',
    );
    expect(events).toEqual([
      { event: "message", data: '{"n":1}' },
      { event: "nexus.usage", data: '{"n":2}' },
      { event: "message", data: "[DONE]" },
    ]);
  });

  it("handles CRLF line endings split between chunks", () => {
    const parser = new SseParser();
    expect(parser.push("data: a\r")).toEqual([]);
    expect(parser.push("\n\r")).toEqual([]);
    expect(parser.push("\ndata: b\r\n\r\n")).toEqual([
      { event: "message", data: "a" },
      { event: "message", data: "b" },
    ]);
  });

  it("ignores comments, joins multi-line data, and strips one leading space", () => {
    const parser = new SseParser();
    const events = parser.push(": keep-alive\ndata:first\ndata:  second\nid: 7\n\n");
    expect(events).toEqual([{ event: "message", data: "first\n second", id: "7" }]);
  });

  it("does not dispatch events without data and resets the event name", () => {
    const parser = new SseParser();
    expect(parser.push("event: orphan\n\ndata: x\n\n")).toEqual([{ event: "message", data: "x" }]);
  });

  it("flushes a final event that lacks the trailing blank line", () => {
    const parser = new SseParser();
    expect(parser.push("event: error\ndata: {}")).toEqual([]);
    expect(parser.flush()).toEqual([{ event: "error", data: "{}" }]);
  });
});

describe("readSse", () => {
  it("decodes multi-byte characters split across chunks and stops at the end", async () => {
    const bytes = new TextEncoder().encode("data: héllo — ✓\n\ndata: [DONE]\n\n");
    // Split inside the two-byte "é" and the three-byte "—".
    const events = await collect(
      streamOf([bytes.slice(0, 8), bytes.slice(8, 15), bytes.slice(15)]),
    );
    expect(events).toEqual([
      { event: "message", data: "héllo — ✓" },
      { event: "message", data: "[DONE]" },
    ]);
  });

  it("stops reading once the signal is aborted", async () => {
    const controller = new AbortController();
    const encoder = new TextEncoder();
    let source!: ReadableStreamDefaultController<Uint8Array>;
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        source = c;
      },
    });
    const seen: string[] = [];
    const reading = (async () => {
      for await (const event of readSse(stream, controller.signal)) {
        seen.push(event.data);
        controller.abort();
        source.enqueue(encoder.encode("data: second\n\n"));
      }
    })();
    source.enqueue(encoder.encode("data: first\n\n"));
    await reading;
    expect(seen).toEqual(["first"]);
  });
});
