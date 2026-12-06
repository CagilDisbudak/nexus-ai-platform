/**
 * Live execution timeline over Server-Sent Events.
 *
 * `EventSource` cannot send the Authorization header (access tokens live only in memory), so the stream is
 * read with `fetch` and parsed by `readSse`. A dropped connection reconnects with `Last-Event-ID`, so no
 * event is lost or repeated; the server ends the stream with an `end` event when the execution tree is
 * finished or paused. Event ids are opaque strings: they are stored and sent back verbatim, never parsed
 * or compared, and events are shown in arrival order (the server guarantees a safe order).
 */

import { agentsApi, type ExecutionStatus } from "@/lib/api/agents";
import { isApiError } from "@/lib/api/errors";
import { readSse, type SseEvent } from "@/lib/sse";

export interface TimelineEntry {
  /** Opaque SSE event id (for example "123456-42"); only ever compared for equality. */
  id: string;
  type: string;
  executionId: string;
  createdAt: string;
  payload: Record<string, unknown>;
}

export type ConnectionState = "connecting" | "live" | "reconnecting";

export type StreamOpener = (
  executionId: string,
  lastEventId: string | undefined,
  signal: AbortSignal,
) => Promise<Response>;

export interface FollowOptions {
  executionId: string;
  signal: AbortSignal;
  /** Resume after this event (the `id` of the last event already shown). */
  lastEventId?: string;
  onEvent: (entry: TimelineEntry) => void;
  /** The server closed the timeline: the tree finished (or paused) with this root status. */
  onEnd: (status: ExecutionStatus | null) => void;
  onConnectionChange?: (state: ConnectionState) => void;
  /** Base delay before reconnecting; grows with consecutive failures (default 1 s). */
  retryDelayMs?: number;
  /** Consecutive failed connections before giving up (default 8). */
  maxRetries?: number;
  open?: StreamOpener;
}

/** Convert one SSE event of the execution stream into a timeline entry (null for unknown shapes). */
export function toTimelineEntry(event: SseEvent): TimelineEntry | null {
  const id = event.id;
  if (id === undefined || id === "") return null;
  let data: unknown;
  try {
    data = JSON.parse(event.data);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null) return null;
  const {
    execution_id: executionId,
    created_at: createdAt,
    ...payload
  } = data as Record<string, unknown>;
  return {
    id,
    type: event.event,
    executionId: typeof executionId === "string" ? executionId : "",
    createdAt: typeof createdAt === "string" ? createdAt : "",
    payload,
  };
}

function wait(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, milliseconds);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

/**
 * Follow an execution's timeline until the server ends it, the signal aborts, or reconnecting fails
 * `maxRetries` times in a row (then the last error is thrown). Client errors (403, 404) are not retried.
 */
export async function followExecution(options: FollowOptions): Promise<void> {
  const {
    executionId,
    signal,
    onEvent,
    onEnd,
    onConnectionChange,
    retryDelayMs = 1000,
    maxRetries = 8,
    open = agentsApi.stream,
  } = options;
  let lastEventId = options.lastEventId;
  let failures = 0;
  let lastError: unknown;

  while (!signal.aborted) {
    onConnectionChange?.(failures === 0 ? "connecting" : "reconnecting");
    try {
      const response = await open(executionId, lastEventId, signal);
      if (!response.body) throw new Error("The timeline stream has no body.");
      onConnectionChange?.("live");
      for await (const event of readSse(response.body, signal)) {
        failures = 0;
        if (event.event === "end") {
          let status: ExecutionStatus | null = null;
          try {
            status = (JSON.parse(event.data) as { status?: ExecutionStatus | null }).status ?? null;
          } catch {
            status = null;
          }
          onEnd(status);
          return;
        }
        const entry = toTimelineEntry(event);
        if (entry === null) continue;
        lastEventId = entry.id;
        onEvent(entry);
      }
      if (signal.aborted) return;
      lastError = new Error("The timeline stream closed unexpectedly.");
    } catch (error) {
      if (signal.aborted) return;
      if (isApiError(error) && error.status >= 400 && error.status < 500) throw error;
      lastError = error;
    }
    failures += 1;
    if (failures > maxRetries) throw lastError;
    await wait(retryDelayMs * Math.min(failures, 5), signal);
  }
}
