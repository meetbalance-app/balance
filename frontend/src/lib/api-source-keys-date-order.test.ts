import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

/**
 * THE KEYS SCREEN SENDS THE DATE ORDER (#1866). The routes take the reader's answer to how a CSV's
 * dates read since #1864; the screen asks it now, and the two calls put it on the wire as
 * `date_order`, the field the routes read. No answer, no field: the file or the country decides.
 */
afterEach(() => {
  vi.unstubAllGlobals();
});

const FILE = new File(["Date,Amount\n09/10/2026,-12.50\n"], "bank.csv", { type: "text/csv" });

function sent(fetchMock: ReturnType<typeof vi.fn>): FormData {
  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  return init.body as FormData;
}

describe("the keys routes' date order", () => {
  it.each([
    ["plan", () => api.transactions.planSourceKeys(FILE, "acc_chk", "mdy")],
    ["write", () => api.transactions.writeSourceKeys(FILE, "acc_chk", "mdy")],
  ])("the %s sends the answer", async (_name, call) => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await call();

    expect(sent(fetchMock).get("date_order")).toBe("mdy");
    expect(sent(fetchMock).get("account_id")).toBe("acc_chk");
  });

  it("sends no date order where none was chosen", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await api.transactions.planSourceKeys(FILE, "acc_chk");

    expect(sent(fetchMock).has("date_order")).toBe(false);
  });
});
