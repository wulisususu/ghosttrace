import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, newIdempotencyKey } from "../api/client";
import { mockFetch } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); document.cookie = "ghosttrace_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT"; });

describe("api client", () => {
  it("sends CSRF and Idempotency-Key on writes, not on reads", async () => {
    document.cookie = "ghosttrace_csrf=csrf-123";
    const calls = mockFetch({ "/api/v1/x": { body: { ok: true } } });
    await api("GET", "/api/v1/x");
    await api("POST", "/api/v1/x", { body: { a: 1 }, idempotencyKey: "ui-key-1" });
    const read = calls[0].init?.headers as Record<string, string>;
    const write = calls[1].init?.headers as Record<string, string>;
    expect(read["X-CSRF-Token"]).toBeUndefined();
    expect(write["X-CSRF-Token"]).toBe("csrf-123");
    expect(write["Idempotency-Key"]).toBe("ui-key-1");
    expect(calls[1].init?.body).toBe(JSON.stringify({ a: 1 }));
  });

  it("parses the GhostTrace error body", async () => {
    mockFetch({ "/api/v1/y": { status: 409, body: { error: { code: "version_conflict", message: "reload" }, request_id: "req_1" } } });
    await expect(api("POST", "/api/v1/y")).rejects.toMatchObject({ status: 409, code: "version_conflict", requestId: "req_1" });
    await expect(api("POST", "/api/v1/y")).rejects.toBeInstanceOf(ApiError);
  });

  it("creates unique idempotency keys", () => {
    expect(newIdempotencyKey()).not.toBe(newIdempotencyKey());
  });
});
