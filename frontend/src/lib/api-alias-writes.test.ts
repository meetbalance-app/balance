import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

/**
 * A REFUSED ALIAS WRITE IS A FAILURE (#1383). The Shops screen's change and delete resolved on a 4xx
 * or 5xx, so the screen said it had saved what the server had refused.
 */
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the Shops screen's alias writes", () => {
  it.each([
    ["change", () => api.system.patchMerchantAlias(7, "cat_groceries")],
    ["delete", () => api.system.deleteMerchantAlias(7)],
  ])("%s rejects when the server refuses", async (_name, call) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 500 })),
    );
    await expect(call()).rejects.toThrow(/500/);
  });

  it("resolves when the server agrees", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 200 })),
    );
    await expect(api.system.patchMerchantAlias(7, "cat_groceries")).resolves.toBeUndefined();
  });
});
