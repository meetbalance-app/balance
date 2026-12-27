/**
 * The frontend half of the money core (#1846, plan #1811): whole minor units, read from text
 * without a float, added within one currency, allocated so the parts add up, formatted by `Intl`.
 *
 * The frontend has no property-testing library, so the properties run over generated tables: a
 * seeded generator, the same draws on every run. The exponent table is held to the backend's, read
 * from `backend/app/core/money.py` itself, so a currency changed on one side fails here.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  addMinor,
  allocateMinor,
  amountOf,
  CurrencyMismatchError,
  decimalOf,
  divideMinor,
  formatMinor,
  MINOR_EXPONENTS,
  minorExponent,
  minorOf,
  type MinorAmount,
  parseMinor,
  subMinor,
  sumAmounts,
  sumMinor,
} from "./money";

const BACKEND_MONEY = readFileSync(
  resolve(__dirname, "../../../backend/app/core/money.py"),
  "utf8",
);
const SOURCE = readFileSync(resolve(__dirname, "money.ts"), "utf8");
const FOUR = ["EUR", "USD", "JPY", "KWD"] as const;

/** A seeded generator (mulberry32): the same draws on every run, so a failure can be replayed. */
function draws(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A whole number from `low` to `high`, both included. */
function between(next: () => number, low: number, high: number): number {
  return low + Math.floor(next() * (high - low + 1));
}

function money(minor: number, currency = "EUR"): MinorAmount {
  return { minor, currency };
}

/** `minor` written as the decimal it is, independently of the module under test. */
function written(minor: number, exponent: number): string {
  const digits = String(Math.abs(minor)).padStart(exponent + 1, "0");
  const point = digits.length - exponent;
  const text = exponent ? `${digits.slice(0, point)}.${digits.slice(point)}` : digits;
  return minor < 0 ? `-${text}` : text;
}

describe("the exponent per currency", () => {
  it("is the backend's table, currency for currency", () => {
    const table = /_MINOR_EXPONENTS: dict\[str, int\] = \{([^}]*)\}/.exec(BACKEND_MONEY)?.[1] ?? "";
    const backend = Object.fromEntries(
      [...table.matchAll(/"([A-Z]{3})": (\d)/g)].map(([, code, exponent]) => [
        code,
        Number(exponent),
      ]),
    );

    expect(Object.keys(backend).length).toBeGreaterThan(20);
    expect(MINOR_EXPONENTS).toEqual(backend);
  });

  it("has the backend's default for every other code", () => {
    const fallback = /_MINOR_EXPONENTS\.get\(currency, (\d)\)/.exec(BACKEND_MONEY)?.[1];

    expect(fallback).toBe("2");
    expect(minorExponent("EUR")).toBe(2);
    expect(minorExponent("XYZ")).toBe(2);
  });

  it.each([
    ["JPY", 0],
    ["KRW", 0],
    ["ISK", 0],
    ["KWD", 3],
    ["BHD", 3],
    ["TND", 3],
    ["USD", 2],
    ["GBP", 2],
  ])("gives %s %i decimals", (currency, exponent) => {
    expect(minorExponent(currency)).toBe(exponent);
  });

  it.each(["eur", "EU", "EURO", "E1R", "", " EUR"])("refuses %j as a currency", (code) => {
    expect(() => minorExponent(code)).toThrow(
      new RangeError("a currency is a three-letter ISO 4217 code in capitals"),
    );
  });
});

describe("reading an amount from text", () => {
  it.each([
    ["12.34", "EUR", 1234],
    ["-0.50", "EUR", -50],
    ["+3.1", "EUR", 310],
    [" 7 ", "EUR", 700],
    ["12.340", "EUR", 1234],
    ["007", "EUR", 700],
    ["1234", "JPY", 1234],
    ["-7", "JPY", -7],
    ["1.234", "KWD", 1234],
    ["0.001", "KWD", 1],
  ])("reads %j in %s as %i minor units", (text, currency, minor) => {
    expect(parseMinor(text, currency)).toEqual({ minor, currency });
  });

  it.each([
    // Each is one a float gets wrong: 0.29 * 100 is 28.999999999999996, and
    // Math.round(90071992547409.87 * 100) is 9007199254740988.
    ["0.29", "EUR", 29],
    ["1.15", "USD", 115],
    ["4.35", "EUR", 435],
    ["90071992547409.87", "EUR", 9007199254740987],
    ["90071992547409.90", "EUR", 9007199254740990],
    ["90071992547409.91", "EUR", Number.MAX_SAFE_INTEGER],
    ["9007199254740991", "JPY", Number.MAX_SAFE_INTEGER],
  ])("reads %j exactly, never through a float", (text, currency, minor) => {
    expect(parseMinor(text, currency)).toEqual({ minor, currency });
  });

  it("calls no float parser", () => {
    expect(SOURCE).not.toMatch(/parseFloat|toFixed/);
  });

  it("reads minus zero as zero", () => {
    expect(Object.is(parseMinor("-0.00", "EUR")?.minor, 0)).toBe(true);
  });

  it.each([
    ["12.345", "EUR"],
    ["1.5", "JPY"],
    ["1.2345", "KWD"],
    ["", "EUR"],
    [" ", "EUR"],
    ["abc", "EUR"],
    ["1e3", "EUR"],
    ["12,34", "EUR"],
    ["1 234.00", "EUR"],
    [".5", "EUR"],
    ["5.", "EUR"],
    ["--1", "EUR"],
    ["€12.34", "EUR"],
    ["NaN", "EUR"],
    ["90071992547409.92", "EUR"],
    ["9007199254740992", "JPY"],
  ])("refuses %j in %s rather than rounding or guessing", (text, currency) => {
    expect(parseMinor(text, currency)).toBeNull();
  });

  it("refuses a currency that is not one", () => {
    expect(() => parseMinor("1.00", "euro")).toThrow(RangeError);
  });

  it.each(FOUR)("round-trips every drawn amount of %s exactly", (currency) => {
    const next = draws(1846);
    const exponent = minorExponent(currency);
    for (let i = 0; i < 2000; i += 1) {
      const minor = between(next, -Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER);
      expect(parseMinor(written(minor, exponent), currency)).toEqual({ minor, currency });
    }
  });
});

describe("adding within one currency", () => {
  it("adds and subtracts whole minor units", () => {
    expect(addMinor(money(10), money(20))).toEqual(money(30));
    expect(subMinor(money(10), money(30))).toEqual(money(-20));
    expect(addMinor(money(5, "JPY"), money(7, "JPY"))).toEqual(money(12, "JPY"));
  });

  it("refuses two currencies, naming both", () => {
    const next = draws(1811);
    for (let i = 0; i < 200; i += 1) {
      const [a, b] = [between(next, 0, 3), between(next, 1, 3)];
      const left = money(between(next, -1e9, 1e9), FOUR[a]);
      const right = money(between(next, -1e9, 1e9), FOUR[(a + b) % 4]);
      expect(() => addMinor(left, right)).toThrow(CurrencyMismatchError);
      expect(() => subMinor(left, right)).toThrow(CurrencyMismatchError);
    }
    expect(() => addMinor(money(1), money(1, "USD"))).toThrow(
      new CurrencyMismatchError("EUR and USD do not add up without a conversion"),
    );
  });

  it("refuses a result past what a number holds exactly", () => {
    expect(() => addMinor(money(Number.MAX_SAFE_INTEGER), money(1))).toThrow(RangeError);
    expect(() => subMinor(money(-Number.MAX_SAFE_INTEGER), money(1))).toThrow(RangeError);
    expect(() => addMinor(money(0.5), money(1))).toThrow(RangeError);
  });
});

describe("allocating by the largest remainder", () => {
  it.each([
    // The same cases as backend/tests/test_money_core.py: one rule on both sides.
    [1000, [1, 1, 1], [334, 333, 333]],
    [5, [1, 2], [2, 3]],
    [5, [2, 1], [3, 2]],
    [2, [1, 1, 1], [1, 1, 0]],
    [-1000, [1, 1, 1], [-334, -333, -333]],
    [-5, [1, 2], [-2, -3]],
    [100, [0, 1, 0, 2], [0, 33, 0, 67]],
    [100, [3, 3, 4], [30, 30, 40]],
    [3, [4, 1], [2, 1]],
    [10, [5, 1, 1], [7, 2, 1]],
    [10, [1, 5, 1], [2, 7, 1]],
    [10, [1, 1, 5], [2, 1, 7]],
    [0, [1, 1], [0, 0]],
    [700, [1], [700]],
  ])("splits %i by %j into %j", (total, weights, parts) => {
    expect(allocateMinor(money(total), weights)).toEqual(parts.map((part) => money(part)));
  });

  it("keeps the currency", () => {
    expect(allocateMinor(money(10, "JPY"), [1, 1, 1])).toEqual([
      money(4, "JPY"),
      money(3, "JPY"),
      money(3, "JPY"),
    ]);
  });

  it("adds up to the total exactly, for every drawn split", () => {
    const next = draws(1849);
    for (let i = 0; i < 2000; i += 1) {
      const total = between(next, -Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER);
      const weights = Array.from({ length: between(next, 1, 20) }, () =>
        next() < 0.2 ? 0 : between(next, 0, 1e6),
      );
      if (!weights.some((weight) => weight > 0)) weights.push(1);
      const parts = allocateMinor(money(total), weights);

      const sum = parts.reduce((acc, part) => acc + BigInt(part.minor), BigInt(0));
      expect(sum).toBe(BigInt(total));
      const whole = weights.reduce((acc, weight) => acc + BigInt(weight), BigInt(0));
      parts.forEach((part, index) => {
        const weight = BigInt(weights[index] ?? 0);
        // Each part is its exact share rounded down or up: less than one unit from it,
        const off = BigInt(part.minor) * whole - BigInt(total) * weight;
        expect(off < whole && -off < whole).toBe(true);
        // and a zero weight gets nothing.
        if (weight === BigInt(0)) expect(part.minor).toBe(0);
      });
      // A debit splits like its credit, mirrored.
      expect(allocateMinor(money(-total), weights).map((part) => part.minor)).toEqual(
        parts.map((part) => (part.minor === 0 ? 0 : -part.minor)),
      );
    }
  });

  it("needs whole weights, none below zero, one above", () => {
    expect(() => allocateMinor(money(100), [])).toThrow(
      new RangeError("allocate needs at least one weight"),
    );
    expect(() => allocateMinor(money(100), [0, 0])).toThrow(
      new RangeError("allocate needs a weight above zero"),
    );
    for (const weight of [-1, 0.5, Number.NaN, Number.POSITIVE_INFINITY, 2 ** 53]) {
      expect(() => allocateMinor(money(100), [1, weight])).toThrow(
        new RangeError("a weight is a whole number, zero or above"),
      );
    }
  });
});

describe("formatting minor units", () => {
  const plain = (text: string) => text.replace(/\s/g, " ");

  it.each([
    [1234, "EUR", "en-US", "€12.34"],
    [-5, "EUR", "en-US", "−€0.05"],
    [-123456, "EUR", "nl-NL", "€ −1.234,56"],
    [0, "EUR", "en-US", "€0.00"],
    [123456, "USD", "en-US", "$1,234.56"],
    [1234, "JPY", "en-US", "¥1,234"],
    [123456, "EUR", "nl-NL", "€ 1.234,56"],
    [Number.MAX_SAFE_INTEGER, "EUR", "en-US", "€90,071,992,547,409.91"],
  ])("writes %i %s in %s as %s", (minor, currency, locale, text) => {
    expect(plain(formatMinor(money(minor, currency), locale))).toBe(text);
  });

  it("writes every decimal the currency has, and no more", () => {
    expect(plain(formatMinor(money(1234, "KWD"), "en-US"))).toMatch(/1\.234$/);
    expect(plain(formatMinor(money(1200, "KWD"), "en-US"))).toMatch(/1\.200$/);
  });

  it("refuses minor units that are not a whole number a number holds exactly", () => {
    expect(() => formatMinor(money(12.5), "en-US")).toThrow(RangeError);
    expect(() => formatMinor(money(2 ** 53), "en-US")).toThrow(RangeError);
  });
});

describe("reading a number the API sent (#1850)", () => {
  it.each([
    [12.34, "EUR", 1234],
    [-0.5, "EUR", -50],
    [0.29, "EUR", 29],
    [1234, "JPY", 1234],
    [1.234, "KWD", 1234],
    [0.001, "KWD", 1],
    [90071992547409.9, "EUR", 9007199254740990],
  ])("reads %d in %s as %i minor units", (amount, currency, minor) => {
    expect(minorOf(amount, currency)).toEqual(money(minor, currency));
  });

  it("reads 0.1 + 0.2 as thirty cents, where the float is 0.30000000000000004", () => {
    expect(0.1 + 0.2).not.toBe(0.3);
    expect(minorOf(0.1 + 0.2, "EUR")).toEqual(money(30));
  });

  it.each([
    [1.005, "EUR", 101],
    [-1.005, "EUR", -101],
    [2.5, "JPY", 3],
    [-2.5, "JPY", -3],
    [1.0005, "KWD", 1001],
    [33.333333333333336, "EUR", 3333],
    [1e-7, "EUR", 0],
  ])("rounds %d in %s once, half away from zero, to %i", (amount, currency, minor) => {
    expect(minorOf(amount, currency)).toEqual(money(minor, currency));
  });

  it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY, 1e21])(
    "reads %s as no figure, never zero",
    (amount) => {
      expect(minorOf(amount, "EUR")).toBeNull();
    },
  );

  it.each(FOUR)("reads every drawn amount of %s back exactly", (currency) => {
    const next = draws(1850);
    const exponent = minorExponent(currency);
    for (let i = 0; i < 2000; i += 1) {
      const minor = between(next, -1e15, 1e15);
      expect(minorOf(Number(written(minor, exponent)), currency)).toEqual({ minor, currency });
    }
  });
});

describe("summing within one currency (#1850)", () => {
  it("adds 0.1 and 0.2 to exactly 0.3", () => {
    expect(sumAmounts([0.1, 0.2], "EUR")).toBe(0.3);
    expect(sumMinor([money(10), money(20)], "EUR")).toEqual(money(30));
  });

  it("adds yen and dinar on their own grids", () => {
    expect(sumAmounts([1200, 34, 5], "JPY")).toBe(1239);
    expect(4.035 + 0.001).not.toBe(4.036);
    expect(sumAmounts([4.035, 0.001], "KWD")).toBe(4.036);
  });

  it("is zero over nothing, in the currency asked", () => {
    expect(sumMinor([], "JPY")).toEqual(money(0, "JPY"));
    expect(sumAmounts([], "EUR")).toBe(0);
  });

  it("is withheld the moment one part is", () => {
    expect(sumAmounts([1, null, 2], "EUR")).toBeNull();
    expect(sumAmounts([1, Number.NaN], "EUR")).toBeNull();
    expect(sumMinor([money(1), null], "EUR")).toBeNull();
  });

  it("refuses another currency and a sum past what a number holds", () => {
    expect(() => sumMinor([money(1, "USD")], "EUR")).toThrow(CurrencyMismatchError);
    expect(() => sumMinor([money(Number.MAX_SAFE_INTEGER), money(1)], "EUR")).toThrow(RangeError);
  });
});

describe("dividing and handing back (#1850)", () => {
  it.each([
    [100, 3, 33],
    [200, 3, 67],
    [-200, 3, -67],
    [5, 2, 3],
    [-5, 2, -3],
    [0, 7, 0],
  ])("divides %i by %i to %i, rounded once, half away from zero", (minor, divisor, share) => {
    expect(divideMinor(money(minor), divisor)).toEqual(money(share));
  });

  it("refuses a divisor that is not a whole number above zero", () => {
    expect(() => divideMinor(money(1), 0)).toThrow(RangeError);
    expect(() => divideMinor(money(1), 1.5)).toThrow(RangeError);
  });

  it.each([
    [30, "EUR", 0.3, "0.30"],
    [-5, "EUR", -0.05, "-0.05"],
    [1234, "JPY", 1234, "1234"],
    [1234, "KWD", 1.234, "1.234"],
    [1, "KWD", 0.001, "0.001"],
  ])("hands %i %s back as %d, written %s", (minor, currency, amount, text) => {
    expect(amountOf(money(minor, currency))).toBe(amount);
    expect(decimalOf(money(minor, currency))).toBe(text);
  });

  it("hands minus zero back as zero", () => {
    expect(Object.is(amountOf(money(-0)), 0)).toBe(true);
  });
});
