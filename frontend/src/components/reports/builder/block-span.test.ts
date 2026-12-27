/**
 * "Er was geen plek waar een blok zijn eigen periode kon melden."
 *
 * Her `besluiten/ANTWOORD-blok-eigen-periode.md` names one live lie: a net-worth block drawing eight
 * quarters on a sheet whose head promises 1–29 August. This pins the measurement that finds it, and
 * the false alarm the first pass had.
 */
import { describe, expect, it } from "vitest";

import { datasetSpan, periodKeyLabel, spanDeviates } from "./block-span";

const AUGUST = { fromDate: "2026-08-01", toDate: "2026-08-29" };

describe("what a block covers", () => {
  it("reads the span off the rows, whichever period column they carry", () => {
    expect(datasetSpan([{ month: "2026-03" }, { month: "2025-11" }, { month: "2026-01" }])).toEqual(
      {
        from: "2025-11",
        to: "2026-03",
        dimension: "month",
      },
    );
    expect(datasetSpan([{ merchant: "Albert Heijn", amount: 12 }])).toBeNull();
    expect(datasetSpan([])).toBeNull();
  });

  it("prefers the coarsest period column when a row carries two", () => {
    /* `month` before `date`: a monthly series that also stamps a day would otherwise be described
       by the day, and "14 aug – 14 aug" says nothing about a block covering a year. */
    const span = datasetSpan([
      { month: "2026-01", date: "2026-01-31" },
      { month: "2026-08", date: "2026-08-14" },
    ]);
    expect(span?.dimension).toBe("month");
  });
});

describe("when that is a deviation the reader must be told about", () => {
  it("calls her eight quarters what they are", () => {
    const span = datasetSpan([{ quarter: "2024-Q4" }, { quarter: "2026-Q3" }]);
    expect(spanDeviates(span, AUGUST)).toBe(true);
  });

  it("does not flag a whole month inside a report that stops on the 29th", () => {
    /* THE FALSE ALARM THIS HAD ON ITS FIRST PASS, and it would have fired on her own example
       report: August as a key CLOSES on the 31st, two days outside a window it is squarely inside.
       Measured on where a period OPENS, that is not a deviation — and nothing else changes. */
    const span = datasetSpan([{ month: "2026-08" }]);
    expect(spanDeviates(span, AUGUST)).toBe(false);
  });

  it("flags a twelve-month trend under a one-month head", () => {
    const span = datasetSpan([{ month: "2025-09" }, { month: "2026-08" }]);
    expect(spanDeviates(span, AUGUST)).toBe(true);
  });

  it("says nothing when it cannot tell", () => {
    /* A shape we do not parse, no period at all, or no report window: three ways to know nothing,
       and all three print no claim rather than a guessed one. */
    expect(spanDeviates({ from: "week 12", to: "week 30", dimension: "period" }, AUGUST)).toBe(
      false,
    );
    expect(spanDeviates(null, AUGUST)).toBe(false);
    expect(spanDeviates({ from: "2020-01", to: "2020-02", dimension: "month" }, null)).toBe(false);
  });
});

describe("a period key on the paper", () => {
  /* THE DEFECT: a block grouped by month printed `2026-08` in its `Maand` column on a Dutch sheet
     whose head read `1-29 augustus 2026`. Measured on :3010, 3 September. The span beside a block
     title had been spelling the same key correctly all along, which is why this is one function
     now and not two answers. */
  const t = (key: string, vars?: Record<string, string | number>) =>
    key === "common.quarterShort" ? `K${vars?.n}` : key;

  it("spells a month key", () => {
    expect(periodKeyLabel("2026-08", t)).toMatch(/2026$/);
    expect(periodKeyLabel("2026-08", t)).not.toBe("2026-08");
  });

  it("spells a quarter key", () => {
    expect(periodKeyLabel("2026-Q3", t)).toBe("K3 2026");
  });

  it("leaves everything it cannot spell exactly as it stands", () => {
    /* A category, a counterparty, an account name and a month number that is not one: four values
       a table prints, none of them a period, none of them this function's business. */
    for (const value of [
      "Groceries",
      "Albert Heijn",
      "Betaalrekening",
      "2026-13",
      "week 12",
      "-",
    ]) {
      expect(periodKeyLabel(value, t)).toBe(value);
    }
  });
});
