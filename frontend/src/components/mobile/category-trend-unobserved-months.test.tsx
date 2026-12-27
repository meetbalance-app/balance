/**
 * Category trends on the phone draw no measured nought where nothing was measured (#1687).
 *
 * MEASURED ON A FRESH INSTANCE, 2 October 2026: a ledger begun on 30 September, and every row of the
 * phone's ribbon drew January to August as filled cells, the mark for "nothing spent this month",
 * for months before any transaction existed, and November and December the same way, months that
 * have not happened. The server says where the ledger begins (`observed_from_month`, #762) and the
 * desktop ribbon (`category-trend-card.tsx`) already leaves both ends unmeasured; the phone read
 * neither. A cell now takes the empty track and the dash for its title before the ledger's month
 * and after the running one, and a real nought inside the ledger keeps its fill.
 */
import { renderWithI18n as render } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NOT_MEASURED } from "@/lib/utils";

const served = vi.hoisted(() => ({ rows: [] as unknown[] }));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  const nothingYet = { data: undefined, isLoading: false, isFetching: false, isError: false };
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, () => nothingYet])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useMultiCategoryTrend: () => ({
      data: served.rows,
      isLoading: false,
      isFetching: false,
      isError: false,
    }),
  };
});

import { CategoryTrendCardMobile } from "./mobile-dashboard-cards";

/** Groceries in 2026 as the server sends it: € 62,41 in September, nought in October so far. */
function groceries(observedFrom: number | null) {
  const months = Array.from({ length: 12 }, () => 0);
  months[8] = 62.41;
  if (observedFrom === null) months[2] = 120; // a long ledger: March holds a figure too
  return {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: null,
    months,
    observed_from_month: observedFrom,
  };
}

/** Each cell's title, January first: the dash for a month not measured, "" for a measured nought. */
function cellTitles(container: HTMLElement): (string | null)[] {
  const cells = container.querySelectorAll(".h-\\[16px\\]");
  return Array.from(cells, (c) => c.getAttribute("title"));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 2, 12));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's category ribbon", () => {
  it("leaves the months before the ledger and after today unmeasured", () => {
    served.rows = [groceries(9)];
    const titles = cellTitles(render(<CategoryTrendCardMobile />).container);
    expect(titles).toHaveLength(12);
    expect(titles.slice(0, 8), "January to August, before the ledger").toEqual(
      Array(8).fill(NOT_MEASURED),
    );
    expect(titles[8], "September holds the groceries").not.toBe(NOT_MEASURED);
    expect(titles[9], "October so far is a measured nought").toBe("");
    expect(titles.slice(10), "November and December have not happened").toEqual([
      NOT_MEASURED,
      NOT_MEASURED,
    ]);
  });

  it("keeps a measured nought as a filled cell on a ledger that covers the year", () => {
    served.rows = [groceries(null)];
    const titles = cellTitles(render(<CategoryTrendCardMobile />).container);
    expect(titles[0], "January: nothing spent, measured").toBe("");
    expect(titles[3], "April: nothing spent, measured").toBe("");
    expect(titles.slice(10)).toEqual([NOT_MEASURED, NOT_MEASURED]);
  });
});
