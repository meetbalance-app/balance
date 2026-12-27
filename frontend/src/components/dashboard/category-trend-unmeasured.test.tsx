/**
 * #1349 — a month the server could not convert is not a month of € 0.
 *
 * A category's month in a currency with no rate arrives as null. The ribbon filled that cell like a
 * measured month and added nothing for it to the row's total, so the row printed the other months
 * as if they were the year. The cell now draws the empty track the unobserved months use, and the
 * row's total is the dash.
 */
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import { NOT_MEASURED, formatEur } from "@/lib/utils";

const YEAR = new Date().getFullYear();

const THIS_YEAR = [
  {
    category_id: "cat_groceries",
    category_name: "Groceries",
    color: null,
    months: [null, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  },
];

/* What the mock serves, per test; the first test's fixture is the default. */
const served: { thisYear: typeof THIS_YEAR; lastYear: typeof THIS_YEAR } = {
  thisYear: THIS_YEAR,
  lastYear: [],
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useCategoryName: actual.useCategoryName,
    useMultiCategoryTrend: (year: number) => ({
      data: year === YEAR ? served.thisYear : year === YEAR - 1 ? served.lastYear : [],
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 1,
    }),
  };
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  served.thisYear = THIS_YEAR;
  served.lastYear = [];
});

describe("a month nobody could measure, on the trend ribbon", () => {
  it("draws the empty track for it and makes the row's total unknown", async () => {
    /* September of this year, so January to March have happened whatever day the suite runs: a
       month still to come draws the same outline, and that would pass this for the wrong reason. */
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(YEAR, 8, 15));
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    // The month cells, titled "name · month: amount" — not the name span, titled with the name.
    const cells = await screen.findAllByTitle(/(groceries|boodschappen) · /i);

    const unmeasured = cells[0]!;
    expect(unmeasured.getAttribute("title")).toMatch(new RegExp(`: ${NOT_MEASURED}$`));
    /* The track: an outline and no fill. A measured zero (March here) has neither — it is empty
       because nothing was spent, and the two may not look alike. */
    expect(unmeasured.getAttribute("style")).toContain("--c-border-soft");
    expect(cells[2]!.getAttribute("style")).not.toContain("--c-border-soft");

    // The row's total is the dash, not the one month that was measured.
    const row = unmeasured.parentElement!.parentElement!;
    expect(row.lastElementChild?.textContent).toBe(NOT_MEASURED);
    expect(row.textContent).not.toContain(formatEur(100, "row"));
  });
});

/**
 * Her F13 line under the card — her answer B3 of 24 September 2026: once per card while it prints
 * a dash, never per row, and gone when it prints none.
 */
describe("her line for the dash under the trend card (B3)", () => {
  const legends = () => document.querySelectorAll("[data-dash-legend]");
  const row = (id: string, name: string, months: (number | null)[]) => ({
    category_id: id,
    category_name: name,
    color: null,
    months,
  });
  // Eight complete months (September of this year), then the months still to come.
  const eight = (v: number) => [v, v, v, v, v, v, v, v, 0, 0, 0, 0];

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(YEAR, 8, 15));
  });

  it("stands once under the card, not once per unmeasured row", async () => {
    served.thisYear = [
      row("cat_groceries", "Groceries", [null, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
      row("cat_rent", "Rent", [null, 50, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
    ];
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    await screen.findAllByTitle(/ · /);
    expect(legends()).toHaveLength(1);
    expect(legends()[0]!.textContent).toContain(formatEur(0, "exact"));
  });

  it("is gone when every month was measured", async () => {
    served.thisYear = [row("cat_groceries", "Groceries", [50, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])];
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    await screen.findAllByTitle(/ · /);
    expect(legends()).toHaveLength(0);
  });

  it("is gone when the only unmeasured row is folded away and the answer is a rise", async () => {
    /* Five measured rows on screen, the sixth — the one with a month nobody measured — behind
       "see all", and a riser, so the answer is a percentage: the card prints no dash. */
    served.thisYear = [
      row("cat_a", "Rent", eight(200)),
      row("cat_b", "Groceries", eight(100)),
      row("cat_c", "Transport", eight(100)),
      row("cat_d", "Insurance", eight(100)),
      row("cat_e", "Energy", eight(100)),
      row("cat_f", "Fees", [null, 5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
    ];
    served.lastYear = [row("cat_a", "Rent", Array(12).fill(100) as number[])];
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    await screen.findAllByTitle(/ · /);
    expect(screen.queryByTitle("Fees")).toBeNull();
    expect(legends()).toHaveLength(0);
  });
});
