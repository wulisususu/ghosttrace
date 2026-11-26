import type { components } from "./schema";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId: string | null = null,
    public details: unknown = undefined,
  ) {
    super(message);
  }
}

function cookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.split("=")[1]) : null;
}

export function newIdempotencyKey(prefix = "ui"): string {
  const random = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${random}`;
}

export interface RequestOptions {
  body?: unknown;
  idempotencyKey?: string;
  signal?: AbortSignal;
}

export async function api<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") {
    const csrf = cookie("ghosttrace_csrf");
    if (csrf) headers["X-CSRF-Token"] = csrf;
    if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  }
  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
  });
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  // A reverse proxy answers 502/504 with an HTML page: never let that surface as a JSON SyntaxError.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the body's shape is checked by the caller's type
  let data: any = undefined;
  if (text) {
    try { data = JSON.parse(text); } catch {
      if (response.ok) throw new ApiError(response.status, "invalid_response", "the server answered with a body that is not JSON");
    }
  }
  if (!response.ok) {
    const err = (data && data.error) || {};
    throw new ApiError(response.status, err.code || "http_error",
      err.message || `HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ""}`,
      (data && data.request_id) || response.headers.get("X-Request-Id") || null, err.details);
  }
  return data as T;
}

export const get = <T>(path: string, signal?: AbortSignal) => api<T>("GET", path, { signal });
export const post = <T>(path: string, body?: unknown, idempotencyKey?: string) =>
  api<T>("POST", path, { body, idempotencyKey });
