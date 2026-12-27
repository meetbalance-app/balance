/**
 * An empty year names itself once the ledger holds two months anywhere (#2061).
 *
 * The empty branch picks one of three sentences: no month yet, one month ("one to go"), or the
 * empty year by name. It counted months only in the shown year and the one before, so a reader
 * with years of history who stepped back to a year before the ledger began read "You have none
 * yet", and a gap year after a single month read "one to go". The count now also takes the months
 * the whole ledger spans, from the first booking day the board already reads.
 *
 * Every case steps the card's own year stepper and asserts the whole sentence, and that the other
 * two are absent, so a branch that printed two of them could not pass.
 */
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import { installationToday, todayIso } from "@/lib/dates";

const YEAR = installationToday().getFullYear();
/** The installation's running month, 0-based. */
const THIS_MONTH = installationToday().getMonth();

const NONE_YET = "A trend needs two months before it has a direction. You have none yet.";
const ONE_TO_GO = "A trend needs two months before it has a direction. You have one — one to go.";
const named = (year: number) => `Nothing recorded in ${year}.`;

/** One category that spent in the given months (0-based) and in no other. */
const spendIn = (...monthIdx: number[]) => [
  {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: null,
    months: Array.from({ length: 12 }, (_, i) => (monthIdx.includes(i) ? 100 : 0)),
  },
];

/* What the mock serves, per test. `firstWholeMonth` undefined is the read still loading, or
   failed: the card then counts its two years alone. */
const served = vi.hoisted(() => ({
  byYear: new Map<number, unknown[]>(),
  firstWholeMonth: undefined as
    | {
        cashflow: string | null;
        spend: string | null;
        cashflow_first_day: string | null;
        cashflow_first_spend_day?: string | null;
      }
    | undefined,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useCategoryName: actual.useCategoryName,
    useMultiCategoryTrend: (year: number) => ({
      data: served.byYear.get(year) ?? [],
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 1,
    }),
    useFirstWholeMonth: () => ({ data: served.firstWholeMonth }),
  };
});

afterEach(() => {
  cleanup();
  served.byYear.clear();
  served.firstWholeMonth = undefined;
});

const ledgerFrom = (firstDay: string | null, firstSpendDay?: string | null) => ({
  cashflow: null,
  spend: null,
  cashflow_first_day: firstDay,
  cashflow_first_spend_day: firstSpendDay,
});

async function renderCard() {
  const { CategoryTrendCard } = await import("./category-trend-card");
  render(<CategoryTrendCard />);
}

function stepBack(times: number) {
  for (let i = 0; i < times; i++) {
    fireEvent.click(screen.getByRole("button", { name: "Previous year" }));
  }
}

/** The card's sentence is exactly `expected`, and neither of the other two is there. */
function expectOnly(expected: string, year: number) {
  const body = document.body.textContent ?? "";
  for (const sentence of [NONE_YET, ONE_TO_GO, named(year)]) {
    if (sentence === expected) expect(body).toContain(sentence);
    else expect(body).not.toContain(sentence);
  }
}

describe("the trend card's empty year", () => {
  it("names a year before the ledger when two earlier years hold months", async () => {
    served.firstWholeMonth = ledgerFrom(`${YEAR - 2}-01-15`);
    served.byYear.set(YEAR - 1, spendIn(0, 1, 2, 3, 4));
    served.byYear.set(YEAR - 2, spendIn(0, 3, 6, 9));
    await renderCard();
    stepBack(4);
    expect(screen.getByText(String(YEAR - 4))).toBeTruthy();
    expectOnly(named(YEAR - 4), YEAR - 4);
  });

  it("names a gap year whose year before holds a single month", async () => {
    served.firstWholeMonth = ledgerFrom(`${YEAR - 3}-12-10`);
    served.byYear.set(YEAR - 3, spendIn(11));
    served.byYear.set(YEAR - 1, spendIn(2, 5, 8));
    served.byYear.set(YEAR, spendIn(0));
    await renderCard();
    stepBack(2);
    expectOnly(named(YEAR - 2), YEAR - 2);
  });

  it("counts down from one when the whole ledger holds one month", async () => {
    // The first of the running month: a day parsed as UTC would land in the month before west of
    // Greenwich, and the ledger would read two months.
    served.firstWholeMonth = ledgerFrom(`${todayIso().slice(0, 7)}-01`);
    served.byYear.set(YEAR, spendIn(THIS_MONTH));
    await renderCard();
    stepBack(1);
    expectOnly(ONE_TO_GO, YEAR - 1);
  });

  it("says none yet on a ledger with nothing in it, in this year and the one before", async () => {
    served.firstWholeMonth = ledgerFrom(null);
    await renderCard();
    expectOnly(NONE_YET, YEAR);
    stepBack(1);
    expectOnly(NONE_YET, YEAR - 1);
  });

  it("counts its two years alone while the ledger's first day has no answer", async () => {
    served.byYear.set(YEAR - 1, spendIn(4, 7));
    await renderCard();
    expectOnly(named(YEAR), YEAR);
  });

  /* Her B16 of 5 October 2026: a year with only income is empty for the spending trends. The
     ledger began this month and holds no spending, so the running year has no month to count:
     the span from the first booking day counts only once the two years shown hold spending. */
  it("says none yet on a ledger that began this month with no spending", async () => {
    served.firstWholeMonth = ledgerFrom(`${todayIso().slice(0, 7)}-01`);
    await renderCard();
    expectOnly(NONE_YET, YEAR);
  });

  /* #2150: the ledger's spending lay outside the two years the card fetches, so it counted none
     and said "none yet" on a ledger with years of it. The server names the first day with money
     out, and from then on the span counts. */
  it("names the shown year when the ledger's spending lies further back", async () => {
    served.firstWholeMonth = ledgerFrom(`${YEAR - 3}-02-10`, `${YEAR - 3}-02-10`);
    served.byYear.set(YEAR - 3, spendIn(1, 4));
    await renderCard();
    stepBack(1);
    expectOnly(named(YEAR - 1), YEAR - 1);
  });

  it("names the shown year when the ledger's spending came later", async () => {
    // Income alone from three years back; the first money out is today.
    served.firstWholeMonth = ledgerFrom(`${YEAR - 3}-02-10`, todayIso());
    served.byYear.set(YEAR, spendIn(THIS_MONTH));
    await renderCard();
    stepBack(2);
    expectOnly(named(YEAR - 2), YEAR - 2);
  });

  it("still says none yet on a ledger of income alone, however far back it began", async () => {
    served.firstWholeMonth = ledgerFrom(`${YEAR - 3}-02-10`, null);
    await renderCard();
    stepBack(1);
    expectOnly(NONE_YET, YEAR - 1);
  });
});
