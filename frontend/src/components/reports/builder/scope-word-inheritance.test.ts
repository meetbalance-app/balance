/**
 * One scope word per scope, per sheet — her A8, reading (a), 4 September 2026.
 *
 * "Op elk vel draagt de bovenste kop die een bereik invoert het bereikwoord; een kop op hetzelfde
 * vel binnen hetzelfde bereik draagt er geen; een blok met een ander bereik draagt zijn eigen
 * woord. Een vervolgvel herhaalt de kop mét woord."
 *
 * WHY PER SHEET AND NOT PER REPORT. She was given three readings and picked the one that costs the
 * most chips: a printed page is read on its own, so page 3 out of a stack has to say for itself
 * what it counted. The two cheaper readings both take the word off pages a reader can be holding.
 *
 * WHY THE RULE IS TESTED AS A PURE FUNCTION. The chip is a trust surface — it exists because a card
 * repayment counted as income for eight months while both screens looked right (#642, #670) — and
 * "which blocks carry it" is exactly the kind of rule that a component test proves only for the
 * fixture it happens to render. Every clause of her sentence is one assertion here.
 */
import { describe, expect, it } from "vitest";

import type { ReportWidgetScope } from "@/lib/types";
import { carriesScopeWord } from "./cover-scope";

const cashflow = (accounts: string[] = ["a1"]): ReportWidgetScope =>
  ({
    name: "cashflow",
    restricts_accounts: true,
    account_ids: accounts,
    account_names: accounts,
  }) as unknown as ReportWidgetScope;

const spend = (): ReportWidgetScope =>
  ({
    name: "spend",
    restricts_accounts: true,
    account_ids: ["a1"],
    account_names: ["a1"],
  }) as unknown as ReportWidgetScope;

describe("the scope word stands once per scope, per sheet", () => {
  it("the first block introduces it and the ones under it inherit", () => {
    const carriers = carriesScopeWord([
      { id: "w1", scope: cashflow() },
      { id: "w2", scope: cashflow() },
      { id: "w3", scope: cashflow() },
    ]);
    expect([...carriers]).toEqual(["w1"]);
  });

  it("a block with another scope carries its own, and hands the standing scope on", () => {
    const carriers = carriesScopeWord([
      { id: "w1", scope: cashflow() },
      { id: "w2", scope: spend() },
      { id: "w3", scope: spend() },
      { id: "w4", scope: cashflow() },
    ]);
    /* w4 carries again: the scope it introduces is not the one standing above it, and a reader
       going down the sheet has been told "spend" in between. */
    expect([...carriers]).toEqual(["w1", "w2", "w4"]);
  });

  it("the same name over different accounts is a different scope", () => {
    const carriers = carriesScopeWord([
      { id: "w1", scope: cashflow(["a1"]) },
      { id: "w2", scope: cashflow(["a1", "a2"]) },
    ]);
    expect([...carriers]).toEqual(["w1", "w2"]);
  });

  it("each sheet starts over — that is the whole of reading (a)", () => {
    const sheet1 = carriesScopeWord([
      { id: "w1", scope: cashflow() },
      { id: "w2", scope: cashflow() },
    ]);
    const sheet2 = carriesScopeWord([
      { id: "w3", scope: cashflow() },
      { id: "w4", scope: cashflow() },
    ]);
    expect([...sheet1]).toEqual(["w1"]);
    expect([...sheet2], "page 3 of a stack says for itself what it counted").toEqual(["w3"]);
  });

  it("null is a figure that reads no transaction: it says so, and ends the standing scope", () => {
    const carriers = carriesScopeWord([
      { id: "w1", scope: cashflow() },
      { id: "w2", scope: null },
      { id: "w3", scope: cashflow() },
    ]);
    /* w2 carries "not a transaction figure" — the backend's own words, never a coverage claim —
       and w3 introduces cashflow again, because nothing between them was carrying it. */
    expect([...carriers]).toEqual(["w1", "w2", "w3"]);
  });

  it("two figures that read no transaction still say it once", () => {
    const carriers = carriesScopeWord([
      { id: "w1", scope: null },
      { id: "w2", scope: null },
    ]);
    expect([...carriers]).toEqual(["w1"]);
  });

  it("a payload from before the stamp carries nothing and breaks the chain", () => {
    /* undefined is not null: the chip renders nothing at all for it, so it cannot stand in for a
       scope the reader was told about, and the next real scope has to introduce itself. */
    const carriers = carriesScopeWord([
      { id: "w1", scope: cashflow() },
      { id: "w2", scope: undefined },
      { id: "w3", scope: cashflow() },
    ]);
    expect([...carriers]).toEqual(["w1", "w3"]);
    expect(carriers.has("w2"), "nothing to say, so nothing said").toBe(false);
  });

  it("an empty sheet asks for nothing", () => {
    expect([...carriesScopeWord([])]).toEqual([]);
  });
});
