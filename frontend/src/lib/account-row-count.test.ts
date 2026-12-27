import { describe, expect, it, vi } from "vitest";

const list = vi.fn();
vi.mock("@/lib/api", () => ({
  api: { transactions: { list: (...args: unknown[]) => list(...args) } },
}));

import { rowsOnAccount } from "./account-row-count";

describe("the rows an account's delete takes along", () => {
  it("counts the transfers and the hidden rows the list leaves out by default", async () => {
    list.mockImplementation(async (filter: { merged_only?: boolean }) => ({
      items: [],
      total: filter.merged_only ? 1 : 2,
    }));

    await expect(rowsOnAccount("acc_pot")).resolves.toBe(3);
    expect(list).toHaveBeenCalledWith({
      account_ids: ["acc_pot"],
      exclude_internal: false,
      page_size: 1,
    });
    expect(list).toHaveBeenCalledWith({
      account_ids: ["acc_pot"],
      merged_only: true,
      exclude_internal: false,
      page_size: 1,
    });
  });

  it("fails as one when either count fails, so the question is asked without a number", async () => {
    list.mockImplementation(async (filter: { merged_only?: boolean }) => {
      if (filter.merged_only) throw new Error("no answer");
      return { items: [], total: 2 };
    });

    await expect(rowsOnAccount("acc_pot")).rejects.toThrow("no answer");
  });
});
