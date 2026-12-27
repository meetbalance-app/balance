import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/lib/api";

/**
 * What the reader is told when a call fails.
 *
 * The backend writes a sentence for every error it raises and, until this layer was fixed, four of
 * the five verbs threw that sentence away and replaced it with `API POST /path → 422 …`. These
 * tests pin the sentence, the structured code, and the one deliberate refusal: a pydantic
 * validation LIST is for a developer, so it must NOT reach a screen.
 */

function respond(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

function mockFetch(res: Response) {
  const spy = vi.fn().mockResolvedValue(res);
  vi.stubGlobal("fetch", spy);
  return spy;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the backend's own sentence reaches the caller", () => {
  it("uses a string detail verbatim on a GET", async () => {
    mockFetch(respond(409, { detail: "A sync is already running." }));
    await expect(api.accounts.list()).rejects.toMatchObject({
      message: "A sync is already running.",
      status: 409,
    });
  });

  it("uses it on POST too — the verb that used to discard it", async () => {
    mockFetch(respond(422, { detail: "Close July before you close August." }));
    await expect(api.sync.trigger()).rejects.toMatchObject({
      message: "Close July before you close August.",
      status: 422,
    });
  });

  it("uses it on PATCH", async () => {
    mockFetch(respond(400, { detail: "This account is not a manual account." }));
    await expect(api.accounts.update("acc-1", { name: "x" })).rejects.toMatchObject({
      message: "This account is not a manual account.",
    });
  });

  it("uses it on DELETE", async () => {
    mockFetch(respond(409, { detail: "This category still has transactions." }));
    await expect(api.categories.delete("cat-1")).rejects.toMatchObject({
      message: "This category still has transactions.",
    });
  });

  it("uses it on PUT", async () => {
    mockFetch(respond(400, { detail: "Not a value this key accepts." }));
    await expect(api.preferences.write("board.order", "not a list")).rejects.toMatchObject({
      message: "Not a value this key accepts.",
    });
  });
});

describe("the structured code", () => {
  it("comes back on every verb, not only GET", async () => {
    const detail = { code: "sync.redirect_url_outdated", message: "Reconnect this bank." };

    mockFetch(respond(400, { detail }));
    await expect(api.accounts.list()).rejects.toMatchObject({
      code: "sync.redirect_url_outdated",
      message: "Reconnect this bank.",
    });

    mockFetch(respond(400, { detail }));
    await expect(api.sync.trigger()).rejects.toMatchObject({
      code: "sync.redirect_url_outdated",
      message: "Reconnect this bank.",
    });
  });

  it("is undefined when the backend sent plain prose", async () => {
    mockFetch(respond(500, { detail: "Something went wrong." }));
    const err = await api.accounts.list().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBeUndefined();
  });
});

describe("the request id is a field, not part of the sentence", () => {
  it("is carried on the error and kept out of the message", async () => {
    mockFetch(respond(409, { detail: "A sync is already running." }, { "x-request-id": "abc123" }));
    const err = (await api.accounts.list().catch((e: unknown) => e)) as ApiError;
    expect(err.requestId).toBe("abc123");
    expect(err.message).toBe("A sync is already running.");
  });

  /* AN UNHANDLED 500 HAS NO HEADER (#2071). The backend's catch-all answers outside the middleware
     that sets X-Request-ID, so its id travels only as `request_id` in the body, beside the plain
     "Internal server error." the reader is asked to report. */
  it("comes from the body when the header is missing", async () => {
    mockFetch(respond(500, { detail: "Internal server error.", request_id: "reqbody1" }));
    const err = (await api.accounts.list().catch((e: unknown) => e)) as ApiError;
    expect(err.requestId).toBe("reqbody1");
    expect(err.message).toBe("Internal server error.");
  });

  it("takes the header over the body when both name one", async () => {
    mockFetch(
      respond(409, { detail: "No.", request_id: "reqbody1" }, { "x-request-id": "reqhead1" }),
    );
    const err = (await api.sync.trigger().catch((e: unknown) => e)) as ApiError;
    expect(err.requestId).toBe("reqhead1");
  });

  it("is undefined when neither the header nor the body names one", async () => {
    mockFetch(respond(500, { detail: "Internal server error." }));
    const err = (await api.accounts.list().catch((e: unknown) => e)) as ApiError;
    expect(err.requestId).toBeUndefined();
  });

  it("reaches a hand-rolled upload that fails through fetchFailure", async () => {
    mockFetch(respond(500, { detail: "Internal server error.", request_id: "requpload1" }));
    const err = (await api.transactions
      .uploadReceipt(new File(["x"], "receipt.pdf"))
      .catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.requestId).toBe("requpload1");
  });
});

describe("what deliberately does NOT reach the reader", () => {
  it("falls back to the technical line for a pydantic validation list", async () => {
    // A raw field/loc/msg dump is worse than the status line it would replace.
    mockFetch(
      respond(
        422,
        {
          detail: [
            { type: "missing", loc: ["body", "report_html"], msg: "Field required", input: {} },
          ],
        },
        { "x-request-id": "req-9" },
      ),
    );
    const err = (await api.sync.trigger().catch((e: unknown) => e)) as ApiError;
    expect(err.message).not.toContain("loc");
    expect(err.message).toContain("422");
    expect(err.message).toContain("req-9");
    expect(err.status).toBe(422);
  });

  it("falls back when the body is not JSON at all", async () => {
    mockFetch(new Response("<html>502 Bad Gateway</html>", { status: 502 }));
    const err = (await api.accounts.list().catch((e: unknown) => e)) as ApiError;
    expect(err.message).toContain("502");
    expect(err.message).not.toContain("<html>");
  });

  it("falls back when the JSON has no detail", async () => {
    mockFetch(respond(500, { error: { code: "http_500" } }));
    const err = (await api.accounts.list().catch((e: unknown) => e)) as ApiError;
    expect(err.message).toContain("500");
  });
});

describe("every verb throws an ApiError", () => {
  it("so a caller can branch on status and code without knowing the verb", async () => {
    const calls: Array<() => Promise<unknown>> = [
      () => api.accounts.list(),
      () => api.sync.trigger(),
      () => api.accounts.update("a", { name: "x" }),
      () => api.categories.delete("c"),
      () => api.preferences.write("board.order", "x"),
    ];
    for (const call of calls) {
      mockFetch(respond(400, { detail: "no" }));
      await expect(call()).rejects.toBeInstanceOf(ApiError);
    }
  });
});
