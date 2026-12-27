import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

import { changesOf } from "@/components/dashboard/manual-row-fields";
import type { TransactionRead } from "@/lib/types";

/**
 * AN AMOUNT A PERSON TYPED IS READ BY `parseMoney`, AND BY NOTHING ELSE (#1331).
 *
 * #574 made the amount fields text fields so a comma could reach the handler, and wrote one parser
 * for what arrives. Fifteen handlers kept their own: `parseFloat("12,50")` is 12 and
 * `Number("250.000,00".replace(",", "."))` is NaN, which one of them then stored as €0. None of them
 * showed an error; the figure was simply wrong. This scans the source for the two shapes, so the
 * next handler written by hand fails here instead of in somebody's ledger.
 */

const SRC = join(__dirname, "..");

/** Places that call `parseFloat` on something that is not a typed amount, each with its reason. */
const NOT_A_TYPED_AMOUNT: Record<string, string> = {
  "components/ui/card-detail.tsx": "a CSS length from getComputedStyle",
  "components/reports/builder/report-builder-studio.tsx": "a CSS length from getComputedStyle",
  "components/dashboard/transaction-parsing.ts":
    "a bank export's machine-written balance, always a point",
};

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" ? [] : sources(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe("typed amounts are read by parseMoney (#1331)", () => {
  const files = sources(SRC).map((path) => ({
    rel: relative(SRC, path),
    text: readFileSync(path, "utf8"),
  }));

  it("no handler calls parseFloat on a typed value", () => {
    const offenders = files
      .filter(({ rel, text }) => /\bparseFloat\(/.test(text) && !(rel in NOT_A_TYPED_AMOUNT))
      .map(({ rel }) => rel);
    expect(offenders).toEqual([]);
  });

  it('no handler swaps the comma for a point and calls Number: "250.000,00" became NaN, then €0', () => {
    const offenders = files
      .filter(({ text }) => /Number\([^()]*\.replace\(\s*["'],["']/.test(text))
      .map(({ rel }) => rel);
    expect(offenders).toEqual([]);
  });

  it("the allow-list names only files that still exist and still call parseFloat", () => {
    for (const rel of Object.keys(NOT_A_TYPED_AMOUNT)) {
      const file = files.find((f) => f.rel === rel);
      expect(file, rel).toBeDefined();
      expect(file?.text, rel).toMatch(/\bparseFloat\(/);
    }
  });
});

/**
 * A STORED FIGURE GOES BACK INTO A FIELD THROUGH `formatNumberInput` (#1576). `String()` writes a
 * point, and `parseMoney` reads a point before three digits the way the reader's language does: in
 * Dutch a quantity of 1,234 went back in as "1.234" and was saved as 1234 on every save of its
 * row. The shape is `String()` of a stored figure in a file that reads its fields with `parseMoney`.
 */
const SEEDED_FIGURE =
  /String\(\s*[\w.]*\b(?:amount|value|current_value|quantity|cost_basis|low_balance_threshold|monthly_budget|target_amount|amount_min|amount_max|expected_monthly_payout)\s*(?:\?\?\s*0\s*)?\)/;

/** A file that still seeds a field that way, with its reason. Empty since #1641: the split editor
 *  keeps each part's text as typed and seeds it through `formatNumberInput`. */
const SEEDED_BY_STRING: Record<string, string> = {};

describe("a stored figure goes back into a field through formatNumberInput (#1576)", () => {
  const files = sources(SRC).map((path) => ({
    rel: relative(SRC, path),
    text: readFileSync(path, "utf8"),
  }));

  it("no field is seeded with String() of a figure it reads back with parseMoney", () => {
    const offenders = files
      .filter(({ rel, text }) => /\bparseMoney\(/.test(text) && !(rel in SEEDED_BY_STRING))
      .filter(({ text }) => SEEDED_FIGURE.test(text))
      .map(({ rel }) => rel);
    expect(offenders).toEqual([]);
  });

  it("the allow-list names only files that still seed that way", () => {
    for (const rel of Object.keys(SEEDED_BY_STRING)) {
      const file = files.find((f) => f.rel === rel);
      expect(file, rel).toBeDefined();
      expect(file?.text, rel).toMatch(SEEDED_FIGURE);
    }
  });
});

describe("a hand-kept row reads a comma the way the reader meant it (#1331)", () => {
  const txn = {
    amount: -10,
    booking_date: "2026-09-01",
    account_id: "a1",
  } as unknown as TransactionRead;
  const draft = (amount: string) => ({
    amount,
    booking_date: "2026-09-01",
    account_id: "a1",
    counterparty_name: "",
    description: "",
  });

  it.each([
    ["-12,50", -12.5],
    ["-1.250,00", -1250],
    ["-1250.50", -1250.5],
  ])("%s is %d", (typed, expected) => {
    expect(changesOf(txn, draft(typed))?.amount).toBeCloseTo(expected, 6);
  });

  it("an amount that cannot be read is refused, never zero", () => {
    expect(changesOf(txn, draft("twaalf"))).toBeNull();
  });
});
