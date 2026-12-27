/**
 * A running sync says what it is doing, in words the reader can read (#1187).
 *
 * The status carries the phase, the account and the count; the header used to fold them into a
 * `title` tooltip, which a phone never shows and a desktop only on hover. The line built here is
 * what both rows render.
 */
import { describe, expect, it } from "vitest";

import { syncProgressLine } from "./sync-progress";

const t = (key: string, vars?: Record<string, string | number>) => {
  const table: Record<string, string> = {
    "header.syncPhase.session": "Checking bank links",
    "header.syncPhase.transactions": "Fetching transactions",
    "header.syncPhase.categorization": "Categorising",
    "header.transactionsCount": `${vars?.count ?? ""} transactions`,
  };
  return table[key] ?? key;
};

describe("syncProgressLine", () => {
  it("is empty while nothing runs", () => {
    expect(syncProgressLine(null, t)).toBe("");
    expect(syncProgressLine({ is_syncing: false, phase: "completed" }, t)).toBe("");
  });

  it("names the phase, the account and the count on the full line", () => {
    expect(
      syncProgressLine(
        {
          is_syncing: true,
          phase: "transactions",
          current_account_name: "Boodschappen",
          transactions_synced: 120,
        },
        t,
      ),
    ).toBe("Fetching transactions · Boodschappen · 120 transactions");
  });

  it("leaves out what the phase does not have yet", () => {
    expect(
      syncProgressLine({ is_syncing: true, phase: "session", transactions_synced: 0 }, t),
    ).toBe("Checking bank links");
  });

  it("gives the compact line the account over the phase word", () => {
    expect(
      syncProgressLine(
        {
          is_syncing: true,
          phase: "transactions",
          current_account_name: "Boodschappen",
          transactions_synced: 120,
        },
        t,
        "compact",
      ),
    ).toBe("Boodschappen · 120 transactions");
    expect(
      syncProgressLine(
        { is_syncing: true, phase: "categorization", transactions_synced: 195 },
        t,
        "compact",
      ),
    ).toBe("Categorising · 195 transactions");
  });

  it("never shows the backend's English progress message", () => {
    const line = syncProgressLine(
      { is_syncing: true, phase: "matching", progress_message: "Matching internal transfers" },
      t,
    );
    expect(line).toBe("header.syncPhase.matching");
    expect(line).not.toContain("internal");
  });
});
