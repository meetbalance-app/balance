/**
 * The error layer, end to end (#445, #475).
 *
 * The backend writes careful prose about a failure and the frontend used to throw it away: sixteen
 * fetches in api.ts built their own message, twelve of them by interpolating the raw response body.
 * A reader who hit a rate limit was shown `API POST /assistant/chat/stream → 429`.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { api, ApiError } from "./api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "x-request-id": "req-test-1" },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("the error layer speaks the backend's sentence", () => {
  it("#475 — a rate-limited chat stream rejects with the limit it hit, not a status line", async () => {
    const sentence = "You have reached the daily limit of 50 questions. It resets at midnight.";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(429, { detail: sentence })),
    );
    const err = await api.assistant
      .chatStream([{ role: "user", content: "hoi" }], "nl", {
        onToken: () => {},
        onActions: () => {},
        onAnswer: () => {},
        onDone: () => {},
      })
      .then(
        () => null,
        (e: unknown) => e,
      );
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(429);
    expect((err as ApiError).message).toBe(sentence);
    expect((err as ApiError).message).not.toContain("/assistant/chat/stream");
  });

  it("#445 — a failed upload carries the backend's detail, never the raw body", async () => {
    const sentence = "That file is not a statement Balance can read.";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(422, { detail: sentence })),
    );
    const err = await api.transactions.uploadAttachment("txn-1", new File(["x"], "x.pdf")).then(
      () => null,
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).message).toBe(sentence);
    expect((err as ApiError).message).not.toContain("{");
    expect((err as ApiError).requestId).toBe("req-test-1");
  });
});
