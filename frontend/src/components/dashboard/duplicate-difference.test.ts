import { describe, expect, it } from "vitest";

import { differenceIn, rowDiffers, shortIban } from "./duplicate-difference";
import type { TransactionRead } from "@/lib/types";

/**
 * The group states its own answer.
 *
 * The dialog used to show a group twice over and leave the reader to find the difference — three
 * lines per transaction, and the one field that actually differs buried among five that do not.
 * These pin what the app now works out on the reader's behalf.
 */
const labels = {
  account: (id: string | null) => id ?? "—",
  category: (id: string | null) => id ?? "—",
};

const tx = (partial: Partial<TransactionRead>): TransactionRead =>
  ({
    id: "t",
    booking_date: "2026-12-04",
    amount: -12.5,
    currency: "EUR",
    counterparty_name: "Uber",
    counterparty_iban: "NL29INGB0000000040",
    description: "Uber | rit",
    account_id: "acc",
    category_id: "cat",
    ...partial,
  }) as TransactionRead;

describe("what makes these rows different", () => {
  /* ON THE CURRENCY'S OWN GRID (#1850). The amount was written with `toFixed(2)` whatever the
     currency: a dinar amount (three decimals) lost its last digit, so -1.234 showed as -1.23 and
     two amounts a fil apart inside one cent (1.231, 1.232) read as one and the pair was called
     identical; and a yen amount carried two decimals it does not have. */
  it("tells two dinar amounts a fil apart, and writes a yen amount without cents", () => {
    const dinar = [
      tx({ id: "a", amount: -1.234, currency: "KWD" }),
      tx({ id: "b", amount: -1.235, currency: "KWD" }),
    ];
    expect(differenceIn(dinar, labels)).toEqual({
      kind: "single",
      field: "amount",
      values: ["-1.234", "-1.235"],
    });
    const oneCent = [
      tx({ id: "a", amount: 1.231, currency: "KWD" }),
      tx({ id: "b", amount: 1.232, currency: "KWD" }),
    ];
    expect(differenceIn(oneCent, labels)).toEqual({
      kind: "single",
      field: "amount",
      values: ["1.231", "1.232"],
    });

    const yen = [
      tx({ id: "a", amount: 1234, currency: "JPY" }),
      tx({ id: "b", amount: 1235, currency: "JPY" }),
    ];
    expect(differenceIn(yen, labels)).toEqual({
      kind: "single",
      field: "amount",
      values: ["1234", "1235"],
    });

    const euro = [tx({ id: "a", amount: -12.5 }), tx({ id: "b", amount: -12.49 })];
    expect(differenceIn(euro, labels)).toEqual({
      kind: "single",
      field: "amount",
      values: ["-12.50", "-12.49"],
    });
  });

  it("calls a pair identical when every comparable field matches", () => {
    const group = [tx({ id: "a" }), tx({ id: "b" })];

    expect(differenceIn(group, labels)).toEqual({ kind: "identical" });
  });

  it("names the one field that differs and lists its values in row order", () => {
    const group = [
      tx({ id: "a", booking_date: "2026-12-04" }),
      tx({ id: "b", booking_date: "2026-12-05" }),
      tx({ id: "c", booking_date: "2026-12-05" }),
    ];

    expect(differenceIn(group, labels)).toEqual({
      kind: "single",
      field: "date",
      values: ["2026-12-04", "2026-12-05", "2026-12-05"],
    });
  });

  it("names them without values when more than one field differs", () => {
    // A list of values per field is a table, and the line has room for a sentence.
    const group = [
      tx({ id: "a", booking_date: "2026-12-04", account_id: "acc1" }),
      tx({ id: "b", booking_date: "2026-12-05", account_id: "acc2" }),
    ];

    expect(differenceIn(group, labels)).toEqual({
      kind: "several",
      fields: ["date", "account"],
    });
  });

  it("reads the date before the IBAN, because that is the order a person looks", () => {
    const group = [tx({ id: "a" }), tx({ id: "b", booking_date: "2026-12-05" })];

    expect(differenceIn(group, labels)).toMatchObject({ field: "date" });
  });

  it("marks every row that is not shared with all the others", () => {
    // 4 dec, 5 dec, 5 dec marks all three: the reader is comparing them, not hunting one outlier.
    const group = [
      tx({ id: "a", booking_date: "2026-12-04" }),
      tx({ id: "b", booking_date: "2026-12-05" }),
      tx({ id: "c", booking_date: "2026-12-05" }),
    ];
    const diff = differenceIn(group, labels);

    expect(group.map((row) => rowDiffers(row, diff, labels, group))).toEqual([true, true, true]);
  });

  it("marks nothing when the group is identical", () => {
    const group = [tx({ id: "a" }), tx({ id: "b" })];
    const diff = differenceIn(group, labels);

    expect(group.every((row) => !rowDiffers(row, diff, labels, group))).toBe(true);
  });
});

describe("an IBAN shortened to the two ends that identify it", () => {
  it("keeps the first four and the last four", () => {
    expect(shortIban("NL29INGB0000000040")).toBe("NL29…0040");
  });

  it("leaves a short one alone rather than making it longer", () => {
    expect(shortIban("NL29INGB0")).toBe("NL29INGB0");
    expect(shortIban(null)).toBe("");
  });
});
