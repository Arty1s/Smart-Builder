import { describe, it, expect, vi, beforeEach } from "vitest";
import { apiFetch, ApiError } from "@/lib/api";

describe("apiFetch error handling", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    (global as any).fetch = vi.fn();
  });

  it("throws ApiError with retryAfter on 429", async () => {
    (global as any).fetch.mockResolvedValue({
      ok: false,
      status: 429,
      headers: new Headers({ "Retry-After": "7" }),
      text: async () => JSON.stringify({ detail: "Too many" }),
    });
    // avoid 401 redirect path
    try {
      await apiFetch("/x");
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError);
      expect((e as ApiError).status).toBe(429);
      expect((e as ApiError).retryAfter).toBe(7);
      expect((e as ApiError).message).toContain("retry after 7s");
    }
  });

  it("throws ApiError on network failure", async () => {
    (global as any).fetch.mockRejectedValue(new Error("offline"));
    try {
      await apiFetch("/x");
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError);
      expect((e as ApiError).status).toBe(0);
    }
  });
});
