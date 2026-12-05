/**
 * Minimal Server-Sent Events parser (WHATWG HTML §9.2) for streams read with `fetch`.
 *
 * `EventSource` cannot send a POST body or an Authorization header, so chat streams are read from a
 * `ReadableStream` and parsed here. Chunks may split lines, fields, or even multi-byte characters anywhere.
 */

export interface SseEvent {
  /** The `event:` field, or "message" when absent. */
  event: string;
  /** `data:` lines joined with "\n". */
  data: string;
  id?: string;
}

export class SseParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];
  private lastId: string | undefined;

  /** Feed decoded text; returns the events completed by this chunk. */
  push(text: string): SseEvent[] {
    this.buffer += text;
    const events: SseEvent[] = [];
    let newline = this.buffer.search(/\r\n|\r|\n/);
    while (newline !== -1) {
      const line = this.buffer.slice(0, newline);
      const separatorLength = this.buffer.startsWith("\r\n", newline) ? 2 : 1;
      // A lone trailing "\r" might be the first half of "\r\n" split across chunks: wait for more input.
      if (this.buffer[newline] === "\r" && newline + 1 === this.buffer.length) break;
      this.buffer = this.buffer.slice(newline + separatorLength);
      const event = this.processLine(line);
      if (event) events.push(event);
      newline = this.buffer.search(/\r\n|\r|\n/);
    }
    return events;
  }

  /** Dispatch a final event when the stream ends without a trailing blank line. */
  flush(): SseEvent[] {
    const events: SseEvent[] = [];
    if (this.buffer) {
      const event = this.processLine(this.buffer.replace(/\r$/, ""));
      this.buffer = "";
      if (event) events.push(event);
    }
    const last = this.dispatch();
    if (last) events.push(last);
    return events;
  }

  private processLine(line: string): SseEvent | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null; // comment / keep-alive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.eventName = value;
    else if (field === "data") this.dataLines.push(value);
    else if (field === "id" && !value.includes("\0")) this.lastId = value;
    return null;
  }

  private dispatch(): SseEvent | null {
    if (this.dataLines.length === 0) {
      this.eventName = "";
      return null;
    }
    const event: SseEvent = {
      event: this.eventName || "message",
      data: this.dataLines.join("\n"),
      ...(this.lastId !== undefined ? { id: this.lastId } : {}),
    };
    this.eventName = "";
    this.dataLines = [];
    return event;
  }
}

/** Read a byte stream as SSE events; stops early when `signal` aborts. */
export async function* readSse(
  stream: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<SseEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  try {
    while (!signal?.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      yield* parser.push(decoder.decode(value, { stream: true }));
    }
    if (!signal?.aborted) {
      yield* parser.push(decoder.decode());
      yield* parser.flush();
    }
  } finally {
    reader.releaseLock();
  }
}
