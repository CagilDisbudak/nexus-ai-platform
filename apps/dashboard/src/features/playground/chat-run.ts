/** Client-side model of one playground request and the parser for the gateway's SSE chat stream. */

import type {
  ChatCompletion,
  CostBasis,
  Money,
  ProviderKind,
  RouteAttempt,
  StreamChunk,
  StreamErrorEvent,
  StreamRouteEvent,
  StreamUsageEvent,
} from "@/lib/api/gateway";
import { readSse } from "@/lib/sse";

/**
 * connecting: request sent, no model selected yet · reasoning: the model reasons (hidden) before
 * answering · streaming: a model was selected and tokens may arrive.
 */
export type RunStatus = "connecting" | "reasoning" | "streaming" | "done" | "stopped" | "error";

export interface RunUsage {
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  /** Included in completionTokens; reasoning text itself is never returned. */
  reasoningTokens: number;
  estimated: boolean;
}

export interface RunInfo {
  status: RunStatus;
  streamed: boolean;
  requestId?: string;
  model?: string;
  providerName?: string;
  providerKind?: ProviderKind;
  simulated?: boolean;
  fallbackFrom?: string | null;
  route: RouteAttempt[];
  usage?: RunUsage;
  cost?: { amount_usd: Money; basis: CostBasis };
  latencyMs?: number;
  ttftMs?: number | null;
  warnings: string[];
  /** The provider failed after streaming started (no fallback is possible then). */
  streamError?: StreamErrorEvent;
  /** The request failed before a response started (problem details or network error). */
  problem?: unknown;
  finishReason?: string | null;
}

export function newRun(streamed: boolean): RunInfo {
  return { status: "connecting", streamed, route: [], warnings: [] };
}

export interface StreamHandlers {
  onRoute: (event: StreamRouteEvent) => void;
  onReasoning: () => void;
  onDelta: (text: string) => void;
  onFinish: (finishReason: string) => void;
  onUsage: (event: StreamUsageEvent) => void;
  onError: (event: StreamErrorEvent) => void;
}

/**
 * Dispatch the gateway's chat stream to handlers until `data: [DONE]`, the end of the stream, or abort.
 * Returns true when the stream was terminated by `[DONE]`.
 */
export async function consumeChatStream(
  body: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  handlers: StreamHandlers,
): Promise<boolean> {
  for await (const event of readSse(body, signal)) {
    if (event.data === "[DONE]") return true;
    switch (event.event) {
      case "nexus.route":
        handlers.onRoute(JSON.parse(event.data) as StreamRouteEvent);
        break;
      case "nexus.reasoning":
        handlers.onReasoning();
        break;
      case "nexus.usage":
        handlers.onUsage(JSON.parse(event.data) as StreamUsageEvent);
        break;
      case "error":
        handlers.onError(JSON.parse(event.data) as StreamErrorEvent);
        break;
      case "message": {
        const chunk = JSON.parse(event.data) as StreamChunk;
        for (const choice of chunk.choices) {
          if (choice.delta.content) handlers.onDelta(choice.delta.content);
          if (choice.finish_reason) handlers.onFinish(choice.finish_reason);
        }
        break;
      }
      default:
        // Unknown events are ignored so newer gateways stay compatible.
        break;
    }
  }
  return false;
}

export function usageFromStream(event: StreamUsageEvent): RunUsage {
  return {
    promptTokens: event.usage.prompt_tokens,
    completionTokens: event.usage.completion_tokens,
    totalTokens: event.usage.total_tokens,
    reasoningTokens: event.usage.reasoning_tokens ?? 0,
    estimated: event.usage.estimated,
  };
}

/** The assistant text and run details of a non-streaming completion. */
export function runFromCompletion(completion: ChatCompletion): { content: string; run: RunInfo } {
  const { nexus, usage } = completion;
  const choice = completion.choices[0];
  return {
    content: choice?.message.content ?? "",
    run: {
      status: "done",
      streamed: false,
      requestId: nexus.request_id,
      model: nexus.model_alias,
      providerName: nexus.provider_name,
      providerKind: nexus.provider_kind,
      simulated: nexus.simulated,
      fallbackFrom: nexus.fallback_from,
      route: nexus.route,
      usage: {
        promptTokens: usage.prompt_tokens,
        completionTokens: usage.completion_tokens,
        totalTokens: usage.total_tokens,
        reasoningTokens: nexus.reasoning_tokens ?? 0,
        estimated: nexus.usage_estimated,
      },
      cost: nexus.cost,
      latencyMs: nexus.latency_ms,
      ttftMs: null,
      warnings: nexus.warnings ?? [],
      finishReason: choice?.finish_reason ?? null,
    },
  };
}
