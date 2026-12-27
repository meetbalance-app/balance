import { describe, expect, it } from "vitest";

import type { AccountRead } from "@/lib/types";

import { byAccountOrder, panelOrder, withGroupOrder } from "./account-order";

/** Only what the order reads; the rest of an account plays no part in it. */
const account = (id: string, name: string, over: Partial<AccountRead> = {}): AccountRead =>
  ({ id, name, is_manual: false, ...over }) as AccountRead;

const ids = (list: AccountRead[]) => list.map((a) => a.id);

describe("the reader's order for accounts (#1078, F40)", () => {
  it("puts the placed accounts first by their number and the rest after them by name", () => {
    const list = [
      account("s", "Spaar"),
      account("z", "Zakelijk", { sort_order: 1 }),
      account("b", "Betaal"),
      account("h", "Huishouden", { sort_order: 0 }),
    ];
    expect(ids([...list].sort(byAccountOrder))).toEqual(["h", "z", "b", "s"]);
  });

  it("reads a list nobody placed by name, as the panel always did", () => {
    const list = [account("z", "Zakelijk"), account("b", "Betaal", { sort_order: null })];
    expect(ids([...list].sort(byAccountOrder))).toEqual(["b", "z"]);
  });

  it("gives the panel's whole order: the bank accounts, then the manual ones", () => {
    const list = [
      account("c", "Contant", { is_manual: true }),
      account("s", "Spaar", { sort_order: 0 }),
      account("t", "Tin", { is_manual: true, sort_order: 1 }),
      account("b", "Betaal"),
    ];
    expect(panelOrder(list)).toEqual(["s", "b", "t", "c"]);
  });

  it("puts one group in its new sequence and leaves every other id where it stood", () => {
    const order = ["s", "b", "t", "c"];
    expect(withGroupOrder(order, ["c", "t"])).toEqual(["s", "b", "c", "t"]);
    expect(withGroupOrder(order, ["b", "s"])).toEqual(["b", "s", "t", "c"]);
  });
});
