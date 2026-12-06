import { useCallback, useEffect, useRef, useState } from "react";

import {
  type ConnectionState,
  followExecution,
  type TimelineEntry,
} from "@/features/agents/execution-stream";
import type { ExecutionStatus } from "@/lib/api/agents";

export type TimelineConnection = ConnectionState | "ended" | "error";

export interface TimelineState {
  entries: TimelineEntry[];
  connection: TimelineConnection;
  endedWith: ExecutionStatus | null;
  error: unknown;
  /** Reconnect after a resume, a retry, or a failed connection (continues after the last event). */
  restart: () => void;
}

/** Follow the live timeline of an execution tree; `onActivity` runs for every new event. */
export function useExecutionTimeline(
  executionId: string,
  handlers: { onActivity?: (entry: TimelineEntry) => void; onEnd?: () => void } = {},
): TimelineState {
  const [entries, setEntries] = useState<TimelineEntry[]>([]);
  const [connection, setConnection] = useState<TimelineConnection>("connecting");
  const [endedWith, setEndedWith] = useState<ExecutionStatus | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [generation, setGeneration] = useState(0);
  const lastEventId = useRef<string | undefined>(undefined);
  const callbacks = useRef(handlers);
  useEffect(() => {
    callbacks.current = handlers;
  });

  useEffect(() => {
    const controller = new AbortController();
    followExecution({
      executionId,
      signal: controller.signal,
      lastEventId: lastEventId.current,
      onConnectionChange: setConnection,
      onEvent: (entry) => {
        lastEventId.current = entry.id;
        setEntries((current) =>
          current.some((item) => item.id === entry.id) ? current : [...current, entry],
        );
        callbacks.current.onActivity?.(entry);
      },
      onEnd: (status) => {
        setEndedWith(status);
        setConnection("ended");
        callbacks.current.onEnd?.();
      },
    }).catch((cause: unknown) => {
      if (controller.signal.aborted) return;
      setError(cause);
      setConnection("error");
    });
    return () => controller.abort();
  }, [executionId, generation]);

  const restart = useCallback(() => {
    setError(null);
    setEndedWith(null);
    setGeneration((value) => value + 1);
  }, []);

  return { entries, connection, endedWith, error, restart };
}
