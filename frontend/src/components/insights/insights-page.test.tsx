import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import type { InsightsCompare, InsightsFinding, InsightsMonth } from "@/lib/types";

/**
 * The Insights page against her brief of 25 September 2026: the masthead's sentence per tone, the
 * three findings in her words, the row of six replaced in place and remembered, "Why?" only with
 * Insights with AI, the page with too little history, and a URL that stays bare until the reader
 * changes something. The four chart sections are stubs here; each has its own test.
 */

const m = vi.hoisted(() => ({
  data: null as InsightsMonth | null,
  ai: false,
  stored: null as string | null,
  /* The first whole month on the cashflow filter (#1744): the first of MONTHS, unless a test says
     otherwise. */
  firstWhole: "2025-01-01" as string | null,
  months: [] as (string | undefined)[],
  write: vi.fn(),
  replace: vi.fn(),
  why: vi.fn(),
  slopeAsked: [] as [number | undefined, number | undefined][],
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/insights",
  useRouter: () => ({ replace: m.replace, push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/hooks/use-api", () => ({
  useInsightsMonth: (month?: string) => {
    m.months.push(month);
    return { data: m.data };
  },
  useAssistantStatus: () => ({
    data: { llm_enabled: m.ai, provider: m.ai ? "anthropic" : null, insights_enabled: m.ai },
  }),
  useInsightWhy: (month: string, number: number, locale: string) => {
    m.why(month, number, locale);
    return { data: { text: "Mostly the school trip to Rome." }, isError: false };
  },
  /* The server's default pair is 2019 against 2025; an asked pair comes back as asked. None while
     the month has no slope, which is how a test says "no second year". */
  useInsightsSlope: (from?: number, to?: number) => {
    m.slopeAsked.push([from, to]);
    if (!m.data?.slope) return { data: null };
    return {
      data: {
        ...m.data.slope,
        previous_year: from ?? 2019,
        year: to ?? 2025,
        running: false,
      },
    };
  },
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useFirstWholeMonth: () => ({ data: { cashflow: m.firstWhole, spend: m.firstWhole } }),
}));
vi.mock("@/lib/reader-prefs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/reader-prefs")>()),
  readLocal: (key: string) => (key === "insights.row" ? m.stored : null),
  writePreference: m.write,
  onReaderPrefChange: () => () => undefined,
}));
/* The years section is part B's; this stub hands the page the three ways a category is chosen
   there — the picker, the view switch and the grid — so the page's own rule is what is measured. */
vi.mock("./years", () => ({
  Years: (p: {
    row: string[];
    selected: string | null;
    view: string;
    onView: (view: "years" | "all") => void;
    onSelect: (id: string) => void;
    onPickMonth: (month: string) => void;
  }) => (
    <div
      data-testid="years"
      data-row={p.row.join(",")}
      data-selected={p.selected ?? ""}
      data-view={p.view}
    >
      <button
        type="button"
        aria-label="picker: groceries"
        onClick={() => p.onSelect("cat_groceries")}
      />
      <button type="button" aria-label="picker: care" onClick={() => p.onSelect("cat_care")} />
      <button type="button" aria-label="all at once" onClick={() => p.onView("all")} />
      <button
        type="button"
        aria-label="grid: gifts, February 2025"
        onClick={() => {
          // What the grid does with a cell (years.tsx): the category, then its month, then back.
          p.onSelect("cat_gifts");
          p.onPickMonth("2025-02");
          p.onView("years");
        }}
      />
    </div>
  ),
}));
vi.mock("./slope", () => ({ Slope: () => <div data-testid="slope" /> }));
/* The table is its own test's; this stub hands the page its year heads, so the page's rule for
   the two years of How it shifts is what is measured. */
vi.mock("./where-money-goes", () => ({
  WhereMoneyGoes: (p: { ends: [number, number] | null; onPickYear: (year: number) => void }) => (
    <div data-testid="where-money-goes" data-ends={p.ends?.join("-") ?? ""}>
      {[2017, 2021, 2025, 2026].map((year) => (
        <button key={year} type="button" onClick={() => p.onPickYear(year)}>
          {`head ${year}`}
        </button>
      ))}
    </div>
  ),
}));
vi.mock("./ribbon", () => ({
  Ribbon: ({ opened }: { opened?: number }) => <div data-testid="ribbon" data-opened={opened} />,
}));
vi.mock("./net-worth", () => ({ NetWorth: () => <div data-testid="net-worth" /> }));

const { InsightsPage } = await import("./insights-page");

const SPARK = [180, 190, 175, 200, 210, 195, 205, 220, 215, 230, 240, 212];

const CATEGORIES: [string, string, number][] = [
  ["cat_housing", "Housing", 1304],
  ["cat_groceries", "Groceries", 512],
  ["cat_shopping", "Shopping", 275],
  ["cat_transport", "Transport", 272],
  ["cat_dining", "Eating out", 240],
  ["cat_leisure", "Leisure", 223],
  ["cat_education", "Education", 212],
  ["cat_care", "Care", 95],
  ["cat_gifts", "Gifts", 40],
];
const DEFAULT_ROW = CATEGORIES.slice(0, 6).map(([id]) => id);

/** January 2025 to September 2026: twenty-one months; the fixture names the third the stepper's floor. */
const MONTHS = Array.from(
  { length: 21 },
  (_, i) => `${2025 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`,
);

const ABOVE = {
  number: 1,
  kind: "category_above_normal",
  category_id: "cat_education",
  value: 212,
  normal: 47,
  difference: 165,
  pct: 351,
  spark: SPARK,
  trip: null,
} satisfies InsightsFinding;
const BELOW = {
  number: 2,
  kind: "category_below_normal",
  category_id: "cat_leisure",
  value: 223,
  normal: 292,
  difference: -69,
  pct: -23.6,
  spark: SPARK,
  trip: null,
} satisfies InsightsFinding;
const STREAK = {
  number: 3,
  kind: "category_streak",
  category_id: "cat_transport",
  months: 5,
  mean: 316,
  normal_before: 199,
  spark: SPARK,
} satisfies InsightsFinding;

function compare(over: Partial<InsightsCompare> = {}): InsightsCompare {
  return {
    base_month: "2026-08",
    spent: 3459,
    income: 4729,
    over: 1270,
    d_spent: 376.3,
    d_income: 16,
    d_over: -359,
    same_spent: false,
    same_income: false,
    same_over: false,
    tone: "expensive",
    ...over,
  };
}

function page(over: Partial<InsightsMonth> = {}): InsightsMonth {
  return {
    base_currency: "EUR",
    month: "2026-09",
    months: MONTHS,
    first_steppable: "2025-03",
    history: "full",
    has_previous_year: true,
    figures: { spent: 3835.2, income: 4744.6, over: 909.4 },
    compare: {
      prev: compare(),
      yoy: compare({ base_month: "2025-09", tone: "ordinary", d_spent: 141 }),
      norm: null,
    },
    categories: CATEGORIES.map(([id, name, value]) => ({
      id,
      name,
      family_id: id,
      family_name: name,
      values: [],
      normals: [],
      value,
      normal: value,
      band: null,
      delta_pct: { prev: null, yoy: null, norm: null },
    })),
    default_row: DEFAULT_ROW,
    findings: [ABOVE, BELOW, STREAK],
    trip: null,
    slope: { year: 2026, previous_year: 2025, through_month: 9, shares: [] },
    cashflow: [],
    cashflow_summary: { kept_months: 0, widest_month: null },
    net_worth: [],
    net_worth_high: null,
    net_worth_change: null,
    ...over,
  };
}

const sentence = () => screen.getByRole("heading", { level: 1 }).textContent;
const years = () => screen.getByTestId("years");

beforeAll(() => {
  // jsdom lays nothing out, so it has nothing to scroll.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  m.data = null;
  m.ai = false;
  m.stored = null;
  m.firstWhole = "2025-01-01";
  m.months = [];
  m.slopeAsked = [];
  window.localStorage.removeItem("balance.locale");
});

describe("InsightsPage", () => {
  it("moves the nearer end of How it shifts to a year head, or the side it falls outside (#1664)", () => {
    m.data = page();
    renderWithI18n(<InsightsPage />);
    const table = () => screen.getByTestId("where-money-goes");
    expect(table().dataset.ends).toBe("2019-2025");
    expect(m.slopeAsked.at(-1)).toEqual([undefined, undefined]);

    // 2021 is two from 2019 and four from 2025: the left end moves.
    fireEvent.click(screen.getByRole("button", { name: "head 2021" }));
    expect(m.slopeAsked.at(-1)).toEqual([2021, 2025]);
    // Before the left end: that side moves.
    fireEvent.click(screen.getByRole("button", { name: "head 2017" }));
    expect(m.slopeAsked.at(-1)).toEqual([2017, 2025]);
    // After the right end: that side moves.
    fireEvent.click(screen.getByRole("button", { name: "head 2026" }));
    expect(m.slopeAsked.at(-1)).toEqual([2017, 2026]);
    expect(table().dataset.ends).toBe("2017-2026");
    // One of the two: nothing changes.
    const asked = m.slopeAsked.length;
    fireEvent.click(screen.getByRole("button", { name: "head 2017" }));
    expect(m.slopeAsked.at(-1)).toEqual([2017, 2026]);
    expect(m.slopeAsked.length).toBeGreaterThanOrEqual(asked);
  });

  it.each([
    ["frugal", -120, 909.4, "A frugal month. You spent €120 less than in August, and kept €909."],
    [
      "expensive",
      376.3,
      909.4,
      "An expensive month. You spent €376 more than in August, and kept €909.",
    ],
    ["ordinary", 30, 909.4, "An ordinary month. You spent €30 more than in August, and kept €909."],
    [
      "shortfall",
      1646,
      -495,
      "A month with a shortfall. You spent €1,646 more than in August, and came €495 short.",
    ],
  ] as const)("says a %s month in her sentence", (tone, dSpent, over, expected) => {
    m.data = page({
      figures: { spent: 3835.2, income: 4744.6, over },
      compare: { prev: compare({ tone, d_spent: dSpent }), yoy: null, norm: null },
    });
    renderWithI18n(<InsightsPage />);
    expect(sentence()).toBe(expected);
  });

  it.each([
    [
      "prev",
      909.4,
      "ordinary",
      "An ordinary month. You spent about the same as in August, and kept €909.",
    ],
    [
      "prev",
      -495,
      "shortfall",
      "A month with a shortfall. You spent about the same as in August, and came €495 short.",
    ],
    [
      "norm",
      909.4,
      "ordinary",
      "An ordinary month. You spent about the same as normal, and kept €909.",
    ],
  ] as const)(
    "says under €15 apart that it was about the same (%s, over %s)",
    (mode, over, tone, expected) => {
      const cmp = compare({
        tone,
        d_spent: 8,
        same_spent: true,
        base_month: mode === "norm" ? null : "2026-08",
      });
      m.data = page({
        figures: { spent: 3835.2, income: 4744.6, over },
        compare: {
          prev: mode === "prev" ? cmp : null,
          yoy: null,
          norm: mode === "norm" ? cmp : null,
        },
      });
      renderWithI18n(<InsightsPage />);
      expect(sentence()).toBe(expected);
    },
  );

  /* HER ANSWER OF 26 SEPTEMBER (#1568): in the running month the base month counts to today's day,
     and the sentence names that bound, against the month before and a year earlier alike. The
     normal gets none. */
  it.each([
    ["prev", "A frugal month. You spent €120 less than in August up to the 15th, and kept €909."],
    [
      "yoy",
      "A frugal month. You spent €120 less than in September 2025 up to the 15th, and kept €909.",
    ],
    ["norm", "A frugal month. You spent €120 less than normal, and kept €909."],
  ] as const)("names the running month's bound in the sentence (%s)", (mode, expected) => {
    const cmp = compare({
      tone: "frugal",
      d_spent: -120,
      base_month: { prev: "2026-08", yoy: "2025-09", norm: null }[mode],
    });
    m.data = page({
      through_day: 15,
      compare: {
        prev: mode === "prev" ? cmp : null,
        yoy: mode === "yoy" ? cmp : null,
        norm: mode === "norm" ? cmp : null,
      },
    });
    renderWithI18n(<InsightsPage />);
    expect(sentence()).toBe(expected);
  });

  it("keeps the bound to the sentence, and off the figures and a past month", () => {
    m.data = page({
      through_day: 15,
      compare: {
        prev: compare({ tone: "ordinary", d_spent: 8, same_spent: true }),
        yoy: null,
        norm: null,
      },
    });
    const running = renderWithI18n(<InsightsPage />);
    expect(sentence()).toBe(
      "An ordinary month. You spent about the same as in August up to the 15th, and kept €909.",
    );
    // The figures under the hairline keep the month's name alone.
    expect(screen.getByText("the same as in August")).toBeInTheDocument();
    expect(screen.getByText("€359 less than in August")).toBeInTheDocument();
    running.unmount();

    // A past month is whole, and so is its base: nothing to bound.
    m.data = page({
      month: "2026-08",
      through_day: null,
      compare: {
        prev: compare({ base_month: "2026-07", tone: "frugal", d_spent: -120 }),
        yoy: null,
        norm: null,
      },
    });
    renderWithI18n(<InsightsPage />);
    expect(sentence()).toBe("A frugal month. You spent €120 less than in July, and kept €909.");
  });

  /* Her words in Dutch and in German, each amount as its language writes it. */
  const HER_WORDS = {
    nl: "Je gaf € 120 minder uit dan in augustus t/m de 15e, en hield € 909 over.",
    de: "Du hast 120 € weniger ausgegeben als im August bis zum 15., und 909 € übrig behalten.",
  };
  it.each(["nl", "de"] as const)("names the bound in her words (%s)", async (locale) => {
    window.localStorage.setItem("balance.locale", locale);
    m.data = page({
      through_day: 15,
      compare: { prev: compare({ tone: "frugal", d_spent: -120 }), yoy: null, norm: null },
    });
    renderWithI18n(<InsightsPage />);
    await waitFor(() => expect(sentence()?.replace(/\s/g, " ")).toContain(HER_WORDS[locale]));
  });

  /* DAY ONE of #1538: six payments from 23 September and no month before it, so no comparison. The
     tone word waits for a month the ledger saw from its 1st; the sentence says what came short. The
     server names the first whole month (#1744): October for a ledger from the 23rd. */
  it.each([
    ["23rd", "2026-10-01", "You spent €157, and came €82 short."],
    ["1st", "2026-09-01", "A month with a shortfall. You spent €157, and came €82 short."],
  ] as const)(
    "judges a shortfall without a comparison only in a whole month (ledger from the %s)",
    (_day, firstWhole, expected) => {
      m.firstWhole = firstWhole;
      m.data = page({
        months: ["2026-09"],
        first_steppable: "2026-09",
        history: "none",
        has_previous_year: false,
        figures: { spent: 156.9, income: 75, over: -81.9 },
        compare: { prev: null, yoy: null, norm: null },
        findings: [],
        slope: null,
      });
      renderWithI18n(<InsightsPage />);
      expect(sentence()).toBe(expected);
    },
  );

  it("shows a dash under each label and no sentence without a ledger", () => {
    m.firstWhole = null;
    m.data = page({
      months: [],
      first_steppable: "2026-09",
      history: "none",
      has_previous_year: false,
      figures: null,
      compare: { prev: null, yoy: null, norm: null },
      categories: [],
      default_row: [],
      findings: [],
      slope: null,
    });
    const { container } = renderWithI18n(<InsightsPage />);
    const kop = container.querySelector('[data-insights="kop"]')?.textContent ?? "";
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(kop.match(/—/g)).toHaveLength(3);
    expect(kop).not.toContain("€");
  });

  /* A MONTH A MISSING RATE WITHHELD (#1581): its income and its difference arrive as null, and
     `null < 0` is false — the sentence said "kept" about a month nobody measured. */
  it("has no sentence about a month whose difference was withheld (#1581)", () => {
    m.data = page({
      figures: { spent: 3835.2, income: null, over: null },
      compare: { prev: null, yoy: null, norm: null },
    });
    const { container } = renderWithI18n(<InsightsPage />);
    const kop = container.querySelector('[data-insights="kop"]')?.textContent ?? "";
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    // What was measured still prints; the two withheld figures are the dash.
    expect(screen.getByText("€3,835")).toBeInTheDocument();
    expect(kop.match(/—/g)).toHaveLength(2);
  });

  it("puts the three figures under the sentence, each with its difference or the same", () => {
    m.data = page({ compare: { prev: compare({ same_income: true }), yoy: null, norm: null } });
    renderWithI18n(<InsightsPage />);
    expect(screen.getByText("€3,835")).toBeInTheDocument();
    expect(screen.getByText("€376 more than in August")).toBeInTheDocument();
    expect(screen.getByText("the same as in August")).toBeInTheDocument();
    expect(screen.getByText("Kept")).toBeInTheDocument();
    expect(screen.getByText("+€909")).toBeInTheDocument();
    expect(screen.getByText("€359 less than in August")).toBeInTheDocument();
    // Money in first, then money out, then what is left (the owner, 25 September 2026).
    const labels = ["Received", "Spent", "Kept"].map((label) => screen.getByText(label));
    expect(
      labels[0]!.compareDocumentPosition(labels[1]!) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      labels[1]!.compareDocumentPosition(labels[2]!) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // A comparison without a base cannot be chosen.
    expect(screen.getByRole("button", { name: "your normal" })).toBeDisabled();
  });

  it("numbers the three findings and says each in her words", () => {
    m.data = page();
    renderWithI18n(<InsightsPage />);
    for (const n of ["01", "02", "03"]) expect(screen.getByText(n)).toBeInTheDocument();
    expect(screen.getByText("+€165")).toBeInTheDocument();
    // One form for 01 and 02, the masthead's (her answer of 25 September, evening): no percentage.
    expect(screen.getByText("You spent €165 more on Education than usual.")).toBeInTheDocument();
    expect(screen.getByText("Usually €47 a month.")).toBeInTheDocument();
    expect(screen.getByText("−€69")).toBeInTheDocument();
    expect(screen.getByText("You spent €69 less on Leisure than usual.")).toBeInTheDocument();
    expect(screen.getByText("Usually €292 a month.")).toBeInTheDocument();
    expect(screen.getByText("5 mo")).toBeInTheDocument();
    expect(screen.getByText("Transport has been above normal for 5 months.")).toBeInTheDocument();
    expect(screen.getByText("On average €316 a month, against €199 before.")).toBeInTheDocument();
  });

  /* Her answer of 28 September, §12: with fewer than three findings they are renumbered from 01,
     fill the first columns, and the grid of three stays. */
  it("renumbers fewer than three findings and keeps the grid of three", () => {
    m.data = page({
      findings: [
        ABOVE,
        {
          number: 3,
          kind: "savings_rate",
          category_id: null,
          pct: 29,
          normal_pct: 35,
          spark: SPARK,
        },
      ],
    });
    const { container } = renderWithI18n(<InsightsPage />);
    const section = container.querySelector('[data-insights="opviel"]')!;
    expect(screen.getByText("01")).toBeInTheDocument();
    expect(screen.getByText("02")).toBeInTheDocument();
    expect(screen.queryByText("03")).toBeNull();
    expect(section.querySelector(".grid-cols-3")).not.toBeNull();
  });

  it("names a trip in the note, and falls back to the share of income kept", () => {
    const trip = {
      country3: "ITA",
      country2: "IT",
      start: "2026-07-08",
      end: "2026-07-19",
      days: 12,
      payments: 31,
      category_ids: ["cat_education"],
    };
    m.data = page({
      findings: [
        { ...ABOVE, trip },
        BELOW,
        {
          number: 3,
          kind: "savings_rate",
          category_id: null,
          pct: 29,
          normal_pct: 35,
          spark: SPARK,
        },
      ],
    });
    renderWithI18n(<InsightsPage />);
    expect(
      screen.getByText(
        "Usually €47 a month. You were in Italy for 12 days: 31 payments outside the Netherlands.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("29%")).toBeInTheDocument();
    expect(screen.getByText("You kept 29% of your income.")).toBeInTheDocument();
    expect(screen.getByText("Normally that is 35%.")).toBeInTheDocument();
    // The share has no category to open, and still its link: to In and out, not to the years.
    const links = screen.getAllByRole("button", { name: "View in the chart" });
    expect(links).toHaveLength(3);
    const before = years().dataset.selected;
    fireEvent.click(links[2]!);
    expect(screen.getByTestId("ribbon").dataset.opened, "the shown month's tooltip").toBe("1");
    expect(years().dataset.selected, "the years keep their row").toBe(before);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    const column = (text: string) => screen.getByText(text).closest("div.flex.flex-col")!;
    expect(column("You kept 29% of your income.").className).toContain("bg-bg-elevated");
    expect(column("You spent €69 less on Leisure than usual.").className).not.toContain(
      "bg-bg-elevated",
    );
  });

  it("says a month with nothing spent in a category as nothing", () => {
    m.data = page({ findings: [ABOVE, { ...BELOW, value: 0, difference: -292 }, STREAK] });
    renderWithI18n(<InsightsPage />);
    expect(screen.getByText("You spent nothing on Leisure.")).toBeInTheDocument();
    expect(screen.getByText("Usually €292 a month.")).toBeInTheDocument();
  });

  it("replaces the chosen category in place from a finding, the picker and the grid", () => {
    m.data = page();
    renderWithI18n(<InsightsPage />);
    // No row of the reader's own: the six largest of the running month.
    expect(years().dataset.row).toBe(DEFAULT_ROW.join(","));
    expect(years().dataset.selected).toBe("cat_housing");

    // A finding outside the row takes the chosen one's slot, and the page scrolls to the years.
    fireEvent.click(screen.getByText("You spent €165 more on Education than usual."));
    const first = ["cat_education", ...DEFAULT_ROW.slice(1)];
    expect(years().dataset.row).toBe(first.join(","));
    expect(years().dataset.selected).toBe("cat_education");
    expect(m.write).toHaveBeenLastCalledWith("insights.row", JSON.stringify(first));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();

    // One already in the row is chosen where it stands, and nothing is written.
    fireEvent.click(screen.getByRole("button", { name: "picker: groceries" }));
    expect(years().dataset.selected).toBe("cat_groceries");
    expect(m.write).toHaveBeenCalledTimes(1);

    // The picker: outside the row, so into the slot of the chosen one — groceries, the second.
    fireEvent.click(screen.getByRole("button", { name: "picker: care" }));
    const second = ["cat_education", "cat_care", ...DEFAULT_ROW.slice(2)];
    expect(years().dataset.row).toBe(second.join(","));
    expect(m.write).toHaveBeenLastCalledWith("insights.row", JSON.stringify(second));

    // The grid: that category and that month, back to the years, never before the stepper's floor.
    fireEvent.click(screen.getByRole("button", { name: "all at once" }));
    expect(years().dataset.view).toBe("all");
    fireEvent.click(screen.getByRole("button", { name: "grid: gifts, February 2025" }));
    const third = ["cat_education", "cat_gifts", ...DEFAULT_ROW.slice(2)];
    expect(years().dataset.row).toBe(third.join(","));
    expect(years().dataset.view).toBe("years");
    expect(m.write).toHaveBeenLastCalledWith("insights.row", JSON.stringify(third));
    expect(m.write).toHaveBeenCalledTimes(3);
    expect(m.months.at(-1)).toBe("2025-03");
  });

  it("keeps a vanished category's place and fills it with the largest one not in the row", () => {
    m.stored = JSON.stringify(["cat_gone", ...DEFAULT_ROW.slice(1, 5), "cat_care"]);
    m.data = page();
    renderWithI18n(<InsightsPage />);
    expect(years().dataset.row).toBe(
      ["cat_housing", ...DEFAULT_ROW.slice(1, 5), "cat_care"].join(","),
    );
    expect(m.write).not.toHaveBeenCalled();
  });

  it("keeps the place of a slot a hard category delete emptied (#1587)", () => {
    // The server empties a deleted category's slot rather than closing it up, and relies on this.
    m.stored = JSON.stringify(["", ...DEFAULT_ROW.slice(1, 5), "cat_care"]);
    m.data = page();
    renderWithI18n(<InsightsPage />);
    expect(years().dataset.row).toBe(
      ["cat_housing", ...DEFAULT_ROW.slice(1, 5), "cat_care"].join(","),
    );
    expect(m.write).not.toHaveBeenCalled();
  });

  it("offers Why? only with Insights with AI, and asks for that finding's explanation", () => {
    m.data = page();
    const off = renderWithI18n(<InsightsPage />);
    expect(screen.queryByRole("button", { name: "Why?" })).toBeNull();
    expect(
      screen.getByText("against what is normal for you · calculated in Balance"),
    ).toBeInTheDocument();
    off.unmount();

    m.ai = true;
    renderWithI18n(<InsightsPage />);
    expect(
      screen.getByText(
        "against what is normal for you · calculated in Balance, explained by the copilot",
      ),
    ).toBeInTheDocument();
    const why = screen.getAllByRole("button", { name: "Why?" });
    expect(why).toHaveLength(3);
    fireEvent.click(why[1]!);
    expect(why[1]).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Mostly the school trip to Rome.")).toBeInTheDocument();
    expect(m.why).toHaveBeenLastCalledWith("2026-09", 2, "en");
  });

  it("gives way to one line under three months, and drops the slope without a last year", () => {
    m.data = page({ history: "none", findings: [], slope: null, has_previous_year: false });
    renderWithI18n(<InsightsPage />);
    expect(screen.getByText("After three months Balance can compare.")).toBeInTheDocument();
    expect(screen.queryByText("What stood out")).toBeNull();
    expect(screen.queryByTestId("years")).toBeNull();
    expect(screen.queryByTestId("slope")).toBeNull();
    // The masthead, in and out, and net worth stay (brief §10).
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.getByTestId("ribbon")).toBeInTheDocument();
    expect(screen.getByTestId("net-worth")).toBeInTheDocument();
  });

  it("stops the stepper at the floor the server names", () => {
    m.data = page({ month: "2025-03" });
    renderWithI18n(<InsightsPage />);
    expect(screen.getByText("March 2025")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous month" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next month" })).toBeEnabled();
  });

  it("keeps the URL bare until the reader changes the month or the comparison", () => {
    m.data = page();
    const first = renderWithI18n(<InsightsPage initialMonth="2026-06" initialCompare="yoy" />);
    // Seeded from the URL, and nothing written back for it.
    expect(m.months[0]).toBe("2026-06");
    expect(screen.getByRole("button", { name: "last year" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(m.replace).not.toHaveBeenCalled();
    first.unmount();

    renderWithI18n(<InsightsPage />);
    expect(m.replace).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "last year" }));
    expect(m.replace).toHaveBeenLastCalledWith("/insights?cmp=yoy", { scroll: false });
    expect(sentence()).toContain("than in September 2025");
    fireEvent.click(screen.getByRole("button", { name: "Previous month" }));
    expect(m.replace).toHaveBeenLastCalledWith("/insights?m=2026-08&cmp=yoy", { scroll: false });
    expect(m.months.at(-1)).toBe("2026-08");
  });
});
