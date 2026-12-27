import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TransactionRead } from "@/lib/types";

import { hideAgain, putBack } from "./hidden-rows";

type Back = { id: string; duplicate_of_id: string };

const unmergeDuplicates = vi.fn((ids: string[]) => Promise.resolve({ restored: ids.length }));
const hideAgainRoute = vi.fn((rows: Back[]) => Promise.resolve({ hidden: rows.length, left: 0 }));

vi.mock("@/lib/api", () => ({
  api: {
    transactions: {
      unmergeDuplicates: (ids: string[]) => unmergeDuplicates(ids),
      hideAgain: (rows: Back[]) => hideAgainRoute(rows),
    },
  },
}));

const hidden = (id: string, survivor: string | null) =>
  ({ id, duplicate_of_id: survivor }) as TransactionRead;

/**
 * THE HIDDEN TAB'S GROUP ACTIONS ARE ONE CALL EACH (#1597). "Put back all" sent the restore a
 * hundred ids per call, and its Undo one call per row: a hide for a row that was its own survivor,
 * a merge for the rows behind each survivor. Without the change the first test counts three calls
 * and the second finds no call on the one route the Undo takes now.
 */
describe("the Hidden tab's group actions", () => {
  beforeEach(() => vi.clearAllMocks());

  it("puts three hundred rows back in one call", async () => {
    const ids = Array.from({ length: 300 }, (_, i) => `imp_${i}`);

    await expect(putBack(ids)).resolves.toBe(300);

    expect(unmergeDuplicates).toHaveBeenCalledTimes(1);
    expect(unmergeDuplicates).toHaveBeenCalledWith(ids);
  });

  it("hides them again the way they were, in one call", async () => {
    const rows = [
      ...Array.from({ length: 200 }, (_, i) => hidden(`imp_${i}`, `eb_${i}`)),
      ...Array.from({ length: 100 }, (_, i) => hidden(`own_${i}`, `own_${i}`)),
      hidden("never_hidden", null),
    ];

    await hideAgain(rows);

    expect(hideAgainRoute).toHaveBeenCalledTimes(1);
    const sent: Back[] = hideAgainRoute.mock.calls[0]?.[0] ?? [];
    expect(sent).toHaveLength(300);
    expect(sent).toContainEqual({ id: "imp_7", duplicate_of_id: "eb_7" });
    expect(sent).toContainEqual({ id: "own_7", duplicate_of_id: "own_7" });
    expect(sent.map((row) => row.id)).not.toContain("never_hidden");
  });

  it("sends nothing for an empty group", async () => {
    await expect(putBack([])).resolves.toBe(0);
    await hideAgain([]);

    expect(unmergeDuplicates).not.toHaveBeenCalled();
    expect(hideAgainRoute).not.toHaveBeenCalled();
  });
});
