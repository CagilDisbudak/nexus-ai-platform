/** RFC 9457 problem details returned by every NexusAI API. */

export interface ProblemFieldError {
  field?: string;
  code: string;
  message: string;
}

interface ProblemBody {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  code?: string;
  instance?: string;
  correlation_id?: string;
  errors?: ProblemFieldError[];
  [member: string]: unknown;
}

const STANDARD_MEMBERS = new Set([
  "type",
  "title",
  "status",
  "detail",
  "code",
  "instance",
  "correlation_id",
  "errors",
]);

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly title: string;
  readonly detail: string;
  readonly correlationId: string | null;
  readonly errors: ProblemFieldError[];
  /** Problem-type-specific members, e.g. `route` or `exclusions` from the LLM gateway. */
  readonly extra: Record<string, unknown>;

  constructor(init: {
    status: number;
    code: string;
    title: string;
    detail: string;
    correlationId?: string | null;
    errors?: ProblemFieldError[];
    extra?: Record<string, unknown>;
  }) {
    super(init.detail || init.title);
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.title = init.title;
    this.detail = init.detail;
    this.correlationId = init.correlationId ?? null;
    this.errors = init.errors ?? [];
    this.extra = init.extra ?? {};
  }

  /** Field errors keyed by field name (nested fields keep their dotted path). */
  get fieldErrors(): Record<string, string[]> {
    const result: Record<string, string[]> = {};
    for (const error of this.errors) {
      if (!error.field) continue;
      (result[error.field] ??= []).push(error.message);
    }
    return result;
  }

  /** Errors that are not attached to a specific field. */
  get generalErrors(): string[] {
    return this.errors.filter((error) => !error.field).map((error) => error.message);
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

export async function parseProblem(response: Response): Promise<ApiError> {
  const correlationHeader = response.headers.get("X-Request-ID");
  const contentType = response.headers.get("Content-Type") ?? "";
  let body: ProblemBody = {};
  if (contentType.includes("json")) {
    try {
      body = (await response.json()) as ProblemBody;
    } catch {
      body = {};
    }
  }
  const extra = Object.fromEntries(
    Object.entries(body).filter(([member]) => !STANDARD_MEMBERS.has(member)),
  );
  return new ApiError({
    status: response.status,
    code: body.code ?? (response.status >= 500 ? "internal_error" : "http_error"),
    title: body.title ?? (response.statusText || "Request failed"),
    detail: body.detail ?? `The server responded with status ${response.status}.`,
    correlationId: body.correlation_id ?? correlationHeader,
    errors: Array.isArray(body.errors) ? body.errors : [],
    extra,
  });
}

export function networkError(cause: unknown): ApiError {
  const error = new ApiError({
    status: 0,
    code: "network_error",
    title: "Network error",
    detail: "The NexusAI API could not be reached. Check your connection and try again.",
  });
  error.cause = cause;
  return error;
}

export function describeError(error: unknown): { title: string; description?: string } {
  if (isApiError(error)) {
    const reference = error.correlationId ? `Reference: ${error.correlationId}` : undefined;
    const detail = [error.detail, ...error.generalErrors].filter(Boolean).join(" ");
    return { title: error.title, description: [detail, reference].filter(Boolean).join(" · ") };
  }
  return {
    title: "Something went wrong",
    description: error instanceof Error ? error.message : undefined,
  };
}
