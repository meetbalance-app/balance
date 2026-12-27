/**
 * A year-over-year comparison must put the same number of months on both sides.
 *
 * THE DEFECT IS A CONSEQUENCE OF THE FIX BESIDE IT. #904 clamped the trend endpoints to the months
 * that have actually happened, so the CURRENT year now arrives with nine months of figures in
 * September while a FINISHED year is returned whole — twelve. The card's "biggest riser" compared
 * one against the other:
 *
 *     pct = (thisYearToDate - lastYearWhole) / lastYearWhole
 *
 * On 7 September a category spending a steady € 100 every month reads MINUS 25% and is dropped by
 * `if (pct <= 0) continue`; a category that genuinely grew 40% reads +5%; in January only a
 * category that outspent its whole previous year in one month can appear at all. The sentence
 * around it — "X groeide van € 8.000 naar € 12.600" — is correct language over a false number,
 * which is the class this card's own comments were written to kill.
 *
 * THE FIX TRIMS THE PRIOR SIDE, never the current one, and only to COMPLETE months. The card
 * already treats the running month as unfinished (`firstFutureMonth` hatches it), so counting a
 * partial September against a whole one would be the same asymmetry a size smaller. In January no
 * complete month exists yet and the riser is simply absent — the card has a sentence for that.
 *
 * THE FIXTURE IS THE ASSERTION. A category that spends € 140 in every complete month this year
 * against € 100 in every month last year has grown 40%. Compared honestly it is a riser and its
 * prior figure is € 100 × (complete months). Compared whole-against-partial the same category
 * comes out NEGATIVE and vanishes from the strip entirely — so this test discriminates in both
 * directions rather than asserting the absence of a string.
 */
import { cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";

const YEAR = new Date().getFullYear();
/** Complete months this year: January up to the month before the running one. */
const COMPLETE = new Date().getMonth();
const PER_MONTH_NOW = 140;
const PER_MONTH_BEFORE = 100;

const months = (n: number, value: number) =>
  Array.from({ length: 12 }, (_, i) => (i < n ? value : 0));

const THIS_YEAR = [
  {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: null,
    months: months(COMPLETE, PER_MONTH_NOW),
  },
];
const LAST_YEAR = [
  {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: null,
    months: months(12, PER_MONTH_BEFORE),
  },
];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useCategoryName: actual.useCategoryName,
    useMultiCategoryTrend: (year: number) => ({
      data: year === YEAR ? THIS_YEAR : year === YEAR - 1 ? LAST_YEAR : [],
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 1,
    }),
  };
});

afterEach(cleanup);

describe("the trend card's biggest riser", () => {
  it("compares the same months on both sides of the year", async () => {
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    // In January every month of this year is still 0, so no row is drawn and there is no title to
    // wait for; the data is in hand at render. Waiting for one anyway threw before the January
    // branch below could run, and the test was red every 1 January.
    if (COMPLETE !== 0) await screen.findAllByTitle(/groceries|boodschappen/i);
    const body = document.body.textContent ?? "";

    /* SEPARATORS STRIPPED, because the suite's locale decides whether 1120 is written 1.120 or
       1,120 and the assertion is about the FIGURE, not its punctuation. The first version of this
       test looked for "1.120" and failed on a render that was otherwise correct. */
    const digits = body.replace(/[.,\u00a0\s]/g, "");

    if (COMPLETE === 0) {
      // JANUARY. No complete month exists, so there is nothing to compare and the riser is
      // absent by design — including the whole-year figure, which is the thing that must not
      // appear on its own.
      expect(digits).not.toContain("1200");
      return;
    }

    const priorSide = PER_MONTH_BEFORE * COMPLETE; // e.g. 800 in September
    const currentSide = PER_MONTH_NOW * COMPLETE; // 1120
    expect(digits).toContain(String(currentSide));
    expect(digits).toContain(String(priorSide));

    // THE FALSE FIGURE. € 1.200 is the whole of last year, and it is only reachable by comparing
    // twelve months against the months that have happened.
    expect(digits).not.toContain("1200");

    // AND THE WORDS SAY WHAT THE FIGURES ARE (#911). `riser.from` is a to-date figure, so the strip
    // may not call it "last year" and the year sentence may not say "a year": the reader is told
    // that both sides are the same months, and that the current one is this year so far.
    expect(body).toMatch(/same months last year|dezelfde maanden vorig jaar/);
    expect(body).toMatch(/this year so far|dit jaar tot nu/);
    expect(body).not.toMatch(/\bto [^.]{0,40}\ba year\b|\bnaar [^.]{0,40}\bper jaar\b/);
  });
});
