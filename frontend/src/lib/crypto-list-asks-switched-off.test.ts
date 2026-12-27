/**
 * INV-3 (#2825): the wallet list asks for the switched-off wallets too.
 *
 * The crypto settings page draws a switched-off wallet: an "Off" pill where the sync time stands,
 * a "Switch back on" button in its opened row (`components/settings/sections/crypto.tsx`:213-262)
 * and a count of the wallets that are off (:442); the help promises it ("A switched-off wallet's
 * opened row also offers **Switch back on**", docs/help/brokers-and-investments.md:96). Its rows
 * come from `api.crypto.list()`, which asks `GET /crypto/wallets` with no parameter, and that route
 * returns active wallets only unless `include_inactive=true` (backend
 * `endpoints/crypto.py`:list_wallets). So a switched-off wallet is never in the list: no pill, no
 * button, an off count of 0, and the wallet can neither be switched back on nor deleted from the UI.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("api.crypto.list", () => {
  it("asks for the switched-off wallets the page draws an Off pill and Switch back on for", () => {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        urls.push(url);
        return new Promise<Response>(() => {});
      }),
    );
    void api.crypto.list();
    expect(urls).toHaveLength(1);
    const asked = new URL(urls[0]!);
    expect(
      asked.searchParams.get("include_inactive"),
      `the settings list asks ${asked.pathname}${asked.search}; the route answers active wallets only ` +
        "without include_inactive=true, so a switched-off wallet never reaches the row that offers " +
        "'Switch back on' (and the page counts 0 wallets off)",
    ).toBe("true");
  });
});
