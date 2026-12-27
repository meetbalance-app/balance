import { beforeAll, describe, expect, it } from "vitest";

import { loadLocaleMessages } from "@/lib/i18n/messages";
import { translate } from "@/lib/i18n/translate";

import { blockCaveats } from "./block-caveats";

const en = (key: string, vars?: Record<string, string | number>) => translate("en", key, vars);
const nl = (key: string, vars?: Record<string, string | number>) => translate("nl", key, vars);

beforeAll(async () => {
  await loadLocaleMessages("nl");
});

describe("what a block could not measure, under its head (#2008)", () => {
  it("names the money flow's leg that was left off for want of a rate", () => {
    const resolved = {
      datasource_key: "money_flow",
      dataset: [
        { source: "Wages", target: "Income", amount: 3000, source_category_id: "cat_9f2a" },
        { source: "Income", target: "Rent", amount: 1000, target_category_id: "cat_7b1c" },
        {
          source: "Income",
          target: "Groceries",
          amount: null,
          target_category_id: "cat_groceries",
        },
      ],
    };
    expect(blockCaveats(resolved, en)).toEqual([
      "Not in the flow, for want of an exchange rate: Groceries",
    ]);
    // The category by its id, in the reader's language.
    expect(blockCaveats(resolved, nl)).toEqual([
      "Niet in de geldstroom, bij gebrek aan een wisselkoers: Boodschappen",
    ]);
  });

  it("says nothing about a flow that drew every leg", () => {
    const resolved = {
      datasource_key: "money_flow",
      dataset: [{ source: "Wages", target: "Income", amount: 3000, source_category_id: "c1" }],
    };
    expect(blockCaveats(resolved, en)).toEqual([]);
  });

  it("names the legs a calculated net-worth month did not know yet, up to the last one", () => {
    const resolved = {
      datasource_key: "net_worth_history",
      dataset: [
        { month: "2026-05", net_worth: 100000, computed: true, unknown_legs: ["asset"] },
        { month: "2026-06", net_worth: 100000, computed: true, unknown_legs: ["account"] },
        { month: "2026-07", net_worth: 105000, computed: true, unknown_legs: [] },
        { month: "2026-08", net_worth: 105500, computed: false, unknown_legs: [] },
      ],
    };
    const [sentence, ...rest] = blockCaveats(resolved, en);
    expect(rest).toEqual([]);
    expect(sentence).toMatch(/^Until Jun 2026 calculated from bookings and valuations/);
    expect(sentence).toMatch(/not known yet: possessions and accounts$/);
  });

  it("says nothing about a line every day of which was known or stored", () => {
    const resolved = {
      datasource_key: "net_worth_history",
      dataset: [
        { month: "2026-07", net_worth: 105000, computed: true, unknown_legs: [] },
        { month: "2026-08", net_worth: 105500, computed: false, unknown_legs: [] },
      ],
    };
    expect(blockCaveats(resolved, en)).toEqual([]);
  });

  it("says why the statement's Crypto line is 0 when a wallet never synced", () => {
    const resolved = {
      datasource_key: "balance_statement",
      dataset: [
        {
          group: "asset",
          kind: "line",
          label: "Crypto",
          amount: 0,
          flags: ["crypto_never_valued"],
        },
        { group: "asset", kind: "total", label: "Total assets", amount: 0 },
      ],
    };
    expect(blockCaveats(resolved, en)).toEqual([
      "A crypto wallet that has never synced counts as 0 here until its first sync.",
    ]);
  });

  it("says nothing for a block without marks, or without an answer", () => {
    expect(blockCaveats(undefined, en)).toEqual([]);
    expect(
      blockCaveats(
        { datasource_key: "balance_statement", dataset: [{ label: "Crypto", amount: 250 }] },
        en,
      ),
    ).toEqual([]);
  });
});
