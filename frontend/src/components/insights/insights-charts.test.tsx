/**
 * What the four Insights charts promise the reader: the picker chooses the way her drawing does and
 * hands the choice to the page to place, a grid cell opens its own month, the slope keeps the
 * chosen category in view, and the notes under the ribbon and net worth say only what the data
 * says.
 */
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { InsightsCategory, InsightsMonth } from "@/lib/types";
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { formatMonthLabel } from "@/lib/utils";

import { NetWorth } from "./net-worth";
import { Ribbon } from "./ribbon";
import { Slope } from "./slope";
import { Years } from "./years";

/** January 2025 to September 2026: twenty-one calendar months. */
const MONTHS = Array.from(
  { length: 21 },
  (_, i) => `${2025 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`,
);

function category(
  id: string,
  name: string,
  family: [string, string],
  base: number,
): InsightsCategory {
  const values = MONTHS.map((_, i) => base + i);
  // The server's rule for a month's own normal: the mean of up to twelve months before it, from three.
  const normals = values.map((_, i) => {
    const before = values.slice(Math.max(0, i - 12), i);
    return before.length < 3 ? null : before.reduce((sum, v) => sum + v, 0) / before.length;
  });
  return {
    id,
    name,
    family_id: family[0],
    family_name: family[1],
    values,
    normals,
    value: values[values.length - 1]!,
    normal: base + 14,
    band: [base + 10, base + 17],
    delta_pct: { prev: -10, yoy: 25, norm: null },
  };
}

const FREE: [string, string] = ["f_free", "Free time"];
const DAILY: [string, string] = ["f_daily", "Daily"];
const CATEGORIES = [
  category("c_rent", "Rent", ["f_home", "Home"], 900),
  category("c_food", "Food", DAILY, 400),
  category("c_fun", "Fun", FREE, 300),
  category("c_taxi", "Taxi", ["f_move", "On the way"], 200),
  category("c_gym", "Gym", FREE, 100),
  category("c_books", "Books", FREE, 80),
  category("c_gifts", "Gifts", FREE, 60),
  category("c_pets", "Pets", DAILY, 50),
];
const ROW = ["c_rent", "c_food", "c_fun", "c_taxi", "c_gym", "c_books"];

/** The fixture's categories, Fun with the server's figure for the same month a year earlier. */
const yearEarlier = (value: number) =>
  CATEGORIES.map((c) => (c.id === "c_fun" ? { ...c, year_earlier: value } : c));

function month(overrides: Partial<InsightsMonth> = {}): InsightsMonth {
  return {
    base_currency: "EUR",
    month: "2026-09",
    months: MONTHS,
    first_steppable: "2025-03",
    history: "full",
    has_previous_year: true,
    figures: { spent: 2000, income: 3000, over: 1000 },
    compare: { prev: null, yoy: null, norm: null },
    categories: CATEGORIES,
    default_row: ROW,
    findings: [],
    trip: null,
    slope: null,
    cashflow: [],
    cashflow_summary: { kept_months: 0, widest_month: null },
    net_worth: [],
    net_worth_high: null,
    net_worth_change: null,
    ...overrides,
  };
}

function drawYears(props: Partial<Parameters<typeof Years>[0]> = {}) {
  const handlers = { onSelect: vi.fn(), onView: vi.fn(), onPickMonth: vi.fn() };
  render(<Years data={month()} row={ROW} selected="c_fun" view="years" {...handlers} {...props} />);
  return handlers;
}

const TRIP = {
  country3: "ITA",
  country2: "IT",
  start: "2026-08-24",
  end: "2026-09-04",
  days: 12,
  payments: 14,
  category_ids: ["c_fun"],
};

describe("Over the years", () => {
  it("gives its axis one number of decimals, never a bare ,0K (her A12)", () => {
    // Values from 5,000 to 12,000: the axis steps by 2,500, so 12,500 falls on a half.
    const big = {
      ...category("c_fun", "Fun", FREE, 0),
      values: MONTHS.map((_, i) => 5_000 + i * 350),
      normal: 9_000,
      band: [8_000, 12_000] as [number, number],
    };
    drawYears({ data: month({ categories: CATEGORIES.map((c) => (c.id === "c_fun" ? big : c)) }) });
    const abbreviated = Array.from(document.querySelectorAll("span.absolute.left-0"))
      .map((label) => label.textContent ?? "")
      .filter((label) => /[KM]$/.test(label));
    expect(abbreviated).toContain("12.5K");
    expect(abbreviated).toContain("10.0K");
    expect(abbreviated.every((label) => /[.,]\dK$/.test(label))).toBe(true);
  });

  it("chooses the first match with Enter and hands it to the page to place", async () => {
    const user = userEvent.setup();
    const { onSelect } = drawYears();

    await user.click(screen.getByRole("button", { name: "All 8" }));
    const search = await screen.findByRole("textbox", { name: "Find a category" });
    await waitFor(() => expect(search).toHaveFocus());
    // The chosen category is in the row, so a choice from outside it takes that slot.
    expect(screen.getByText(/takes the place of Fun/)).toBeInTheDocument();

    await user.keyboard("gi{Enter}");

    expect(onSelect).toHaveBeenCalledWith("c_gifts");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("lists every category under its family, the families in the order the server lists them", async () => {
    const user = userEvent.setup();
    drawYears();

    await user.click(screen.getByRole("button", { name: "All 8" }));
    const dialog = await screen.findByRole("dialog");
    const heads = [...dialog.querySelectorAll(".label-micro")];
    expect(heads.map((head) => head.textContent)).toEqual([
      "Home",
      "Daily",
      "Free time",
      "On the way",
    ]);
    const freeTime = [...heads[2]!.parentElement!.querySelectorAll("button")];
    expect(freeTime.map((item) => item.textContent)).toEqual([
      expect.stringContaining("Fun"),
      expect.stringContaining("Gym"),
      expect.stringContaining("Books"),
      expect.stringContaining("Gifts"),
    ]);
  });

  it("closes on Escape without choosing anything", async () => {
    const user = userEvent.setup();
    const { onSelect } = drawYears();

    await user.click(screen.getByRole("button", { name: "All 8" }));
    await screen.findByRole("dialog");
    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("names the last slot when the chosen category is outside the row, and says when nothing matches", async () => {
    const user = userEvent.setup();
    drawYears({ selected: "c_gifts" });

    await user.click(screen.getByRole("button", { name: "All 8" }));
    expect(await screen.findByText(/takes the place of Books/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "Find a category" })).toHaveFocus(),
    );
    await user.keyboard("zzz");
    expect(screen.getByText("No category by that name.")).toBeInTheDocument();
  });

  it("shows each tab's difference against the chosen comparison", () => {
    drawYears({ compare: "yoy" });
    expect(screen.getByRole("button", { name: /^Food/ })).toHaveTextContent("+25%");
  });

  it("falls back to the previous month's difference when no comparison is passed", () => {
    drawYears();
    expect(screen.getByRole("button", { name: /^Food/ })).toHaveTextContent("−10%");
  });

  /* The brief (§6) and her drawing: each marked year runs January to December, the shown one too.
     Shown March 2025, 2025's line holds all twelve months the ledger has, not three. */
  it("draws the shown year through December when a past month is shown", () => {
    const { container } = render(
      <Years
        data={month({ month: "2025-03" })}
        row={ROW}
        selected="c_fun"
        view="years"
        onSelect={vi.fn()}
        onView={vi.fn()}
        onPickMonth={vi.fn()}
      />,
    );
    const shownLine = container.querySelector('path[stroke-width="2.6"]')!;
    expect(shownLine.getAttribute("d")!.match(/[ML]/g)).toHaveLength(12);
  });

  it("names the trip's country on a category the trip paid for", () => {
    drawYears({ data: month({ chart_trips: [TRIP] }) });
    expect(screen.getByText("Italy")).toBeInTheDocument();
  });

  it("leaves the country off a category the trip did not pay for", () => {
    drawYears({ data: month({ chart_trips: [TRIP] }), selected: "c_food" });
    expect(screen.queryByText("Italy")).toBeNull();
  });

  /* Her §3.3 (#1662 v2): a trip is named at its own month in any marked year, not only in the
     shown month — July 2025 while September 2026 is shown. */
  it("names a trip in an earlier marked year at its own month", () => {
    drawYears({
      data: month({ chart_trips: [{ ...TRIP, start: "2025-07-02", end: "2025-07-13" }] }),
    });
    const label = screen.getByText("Italy");
    // July is month 6 of twelve slots: left of the shown September's slot.
    expect(parseFloat(label.style.left)).toBeLessThan(70);
  });

  /* HER ANSWER OF 26 SEPTEMBER (#1568): one way of counting in one line. In the running month the
     value and the normal count to today's day, so a year earlier does too, and says so. */
  it("counts a year earlier to the same day in the running month, and says so", () => {
    drawYears({ data: month({ through_day: 15, categories: yearEarlier(123) }) });
    expect(
      screen.getByText("September 2026: €320 · normal €314 · September 2025 up to the 15th: €123"),
    ).toBeInTheDocument();
  });

  it("names no day on the line of a past month", () => {
    drawYears({ data: month({ month: "2026-08", categories: yearEarlier(307) }) });
    expect(
      screen.getByText("August 2026: €320 · normal €314 · August 2025: €307"),
    ).toBeInTheDocument();
  });

  /* HER ANSWER TO #1662, §3.1 (#1666): every year before the three marked ones is a thin line, in
     the prices of the shown year as the server sent them, and a sentence under the chart says so. */
  const withEarlier = (years: number[], available = true) =>
    month({
      categories: CATEGORIES.map((c) =>
        c.id === "c_fun"
          ? {
              ...c,
              earlier: years.map((year) => ({
                year,
                values: Array.from({ length: 12 }, (_, m) => 250 + m),
              })),
            }
          : c,
      ),
      earlier_prices: { year: 2026, available },
    });
  const thinPaths = () => [
    ...document.querySelectorAll('[data-insights-chart] path[stroke-opacity="0.09"]'),
  ];

  it("draws every earlier year as a thin line and says which, in what prices", () => {
    drawYears({ data: withEarlier([2021, 2022, 2023]) });
    expect(thinPaths()).toHaveLength(3);
    expect(
      screen.getByText(
        "The thin lines are the 3 years before, from 2021, in prices of 2026. Point at one to see it.",
      ),
    ).toBeInTheDocument();
  });

  it("names the one thin line in the singular, and says so when no index converted it", () => {
    drawYears({ data: withEarlier([2023], false) });
    expect(thinPaths()).toHaveLength(1);
    expect(
      screen.getByText("The thin line is 2023, the year before, as spent. Point at it to see it."),
    ).toBeInTheDocument();
  });

  it("draws no thin line and no sentence without earlier years", () => {
    drawYears();
    expect(thinPaths()).toHaveLength(0);
    expect(screen.queryByText(/^The thin line/)).toBeNull();
  });

  it("puts the trip's name on a patch of the card's ground (§3.3)", () => {
    drawYears({ data: month({ chart_trips: [TRIP] }) });
    expect(screen.getByText("Italy").className).toContain("bg-bg-surface");
  });

  /* HER ANSWER TO #1662, §3.5 (#1667): every month of the ledger, a timeline of years above, and a
     crosshair with a tooltip on the square pointed at. */
  const withPcts = (pcts: Record<number, number>) =>
    month({
      categories: CATEGORIES.map((c) =>
        c.id === "c_fun" ? { ...c, normal_pcts: MONTHS.map((_, i) => pcts[i] ?? null) } : c,
      ),
    });

  it("puts a timeline of years above the squares, one per year of the ledger", () => {
    drawYears({ view: "all" });
    expect(screen.getByRole("button", { name: "2025" })).toHaveAttribute("title", "2025");
    expect(screen.getByRole("button", { name: "2026" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Each square is a month, shaded against your own normal. Scroll back in time or pick a year above.",
      ),
    ).toBeInTheDocument();
  });

  it("says a pointed square against its normal and the same month a year before", () => {
    // September 2026 is the last month; its year before is September 2025.
    drawYears({ view: "all", data: withPcts({ 20: 18.4, 19: 2 }) });
    const september = screen.getByRole("button", { name: /^Fun, September 2026: / });
    fireEvent.mouseEnter(september);
    const tooltip = screen.getByRole("tooltip");
    expect(tooltip).toHaveTextContent("September 2026");
    expect(tooltip).toHaveTextContent("18% above normal (€314)");
    expect(tooltip).toHaveTextContent("September 2025: €308");
    // The crosshair: the row's name stands out, another row's is muted.
    expect(screen.getByRole("button", { name: "Fun" }).className).toContain("font-semibold");
    expect(screen.getByRole("button", { name: "Food" }).className).toContain("text-text-muted");

    fireEvent.mouseEnter(screen.getByRole("button", { name: /^Fun, August 2026: / }));
    expect(screen.getByRole("tooltip")).toHaveTextContent(/as normal \(€\d+\)/);
  });

  /* Her drawing (#1662 v2 §3.5): the rows ranked by the last full year, and a category's months
     before its first spending empty — no square to point at, nothing to open. */
  it("ranks the grid's rows as the server orders them and leaves months before a first spending empty", () => {
    const late = CATEGORIES.map((c) => (c.id === "c_pets" ? { ...c, since: "2026-01" } : c));
    drawYears({
      view: "all",
      data: month({ categories: late, grid_order: ["c_pets", ...ROW, "c_gifts"] }),
    });
    const names = screen
      .getAllByRole("button", { name: /^(Rent|Food|Fun|Taxi|Gym|Books|Gifts|Pets)$/ })
      .map((b) => b.textContent);
    expect(names[0]).toBe("Pets");
    expect(screen.queryByRole("button", { name: /^Pets, December 2025: / })).toBeNull();
    expect(screen.getByRole("button", { name: /^Pets, January 2026: / })).toBeInTheDocument();
  });

  it("opens a grid cell's category and month, and never a month before the stepper's floor", async () => {
    const user = userEvent.setup();
    const { onSelect, onPickMonth, onView } = drawYears({ view: "all" });

    await user.click(screen.getByRole("button", { name: /^Food, January 2025: / }));
    expect(onSelect).toHaveBeenCalledWith("c_food");
    expect(onPickMonth).toHaveBeenCalledWith("2025-03");
    expect(onView).toHaveBeenCalledWith("years");

    await user.click(screen.getByRole("button", { name: /^Food, June 2026: / }));
    expect(onPickMonth).toHaveBeenLastCalledWith("2026-06");
  });
});

const SLOPE = {
  year: 2026,
  previous_year: 2025,
  previous_from: null,
  through_month: 9,
  running: true,
  shares: [
    { category_id: "c_rent", previous: 40, current: 30 },
    { category_id: "c_food", previous: 20, current: 22 },
    { category_id: "c_fun", previous: 10, current: 16 },
    { category_id: "c_taxi", previous: 8, current: 9 },
    { category_id: "c_gym", previous: 6, current: 7 },
    { category_id: "c_books", previous: 5, current: 6 },
    { category_id: "c_gifts", previous: 4, current: 5.5 },
    { category_id: "c_pets", previous: 7, current: 4.5 },
  ],
};

describe("How it shifts", () => {
  it("draws the chosen category beside the seven largest, and says who grew and who shrank", () => {
    render(
      <Slope
        data={month()}
        slope={SLOPE}
        selected="c_pets"
        onSelect={vi.fn()}
        pointed={null}
        onPoint={vi.fn()}
      />,
    );

    // One label on each side of its line: the eighth line is there.
    expect(screen.getAllByRole("button", { name: /Pets/ })).toHaveLength(2);
    expect(
      screen.getByText(
        "Fun grew the most, from 10% to 16% of what you spend. Rent shrank the most.",
      ),
    ).toBeInTheDocument();
  });

  it("draws only the seven largest when the chosen one is among them, and a label chooses", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <Slope
        data={month()}
        slope={SLOPE}
        selected="c_fun"
        onSelect={onSelect}
        pointed={null}
        onPoint={vi.fn()}
      />,
    );

    expect(screen.queryAllByRole("button", { name: /Pets/ })).toHaveLength(0);
    await user.click(screen.getAllByRole("button", { name: /Taxi/ })[0]!);
    expect(onSelect).toHaveBeenCalledWith("c_taxi");
  });

  it("names the two years it compares, and lights the line the table points at (#1664)", async () => {
    const user = userEvent.setup();
    const onPoint = vi.fn();
    render(
      <Slope
        data={month()}
        slope={{ ...SLOPE, previous_year: 2019, year: 2025, through_month: 12, running: false }}
        selected="c_rent"
        onSelect={vi.fn()}
        pointed="c_taxi"
        onPoint={onPoint}
      />,
    );

    expect(screen.getByRole("heading", { name: "How it shifts" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Share of your spending, 2019 against 2025. Pick the years in the table, under Per year.",
      ),
    ).toBeInTheDocument();
    for (const label of screen.getAllByRole("button", { name: /Taxi/ })) {
      expect(label.className).toContain("font-semibold");
    }
    await user.hover(screen.getAllByRole("button", { name: /Gym/ })[0]!);
    expect(onPoint).toHaveBeenLastCalledWith("c_gym");
  });

  it("says up to which month a running year counts", () => {
    render(
      <Slope
        data={month()}
        slope={SLOPE}
        selected={null}
        onSelect={vi.fn()}
        pointed={null}
        onPoint={vi.fn()}
      />,
    );
    expect(
      screen.getByText(/^Share of your spending, 2025 against 2026 \(up to /),
    ).toBeInTheDocument();
  });

  /* Her answer of 28 September, §1b: a half first year picked in the table says since when. */
  it("says from which month a half first year counts, at either end", () => {
    render(
      <Slope
        data={month()}
        slope={{ ...SLOPE, previous_from: 6 }}
        selected={null}
        onSelect={vi.fn()}
        pointed={null}
        onPoint={vi.fn()}
      />,
    );
    expect(
      screen.getByText(
        "Share of your spending, 2025 (from June) against 2026 (up to September). Pick the years in the table, under Per year.",
      ),
    ).toBeInTheDocument();
  });
});

const RIBBON = MONTHS.slice(-12).map((m) => ({
  month: m,
  income: m === "2026-05" ? 6000 : 3000,
  spent: m === "2026-01" ? 3500 : 2500,
  over: (m === "2026-05" ? 6000 : 3000) - (m === "2026-01" ? 3500 : 2500),
  income_extra: m === "2026-05" ? ("holiday_pay" as const) : null,
}));

// What the server says of RIBBON: January fell short, May kept the most.
const SUMMARY = { kept_months: 11, widest_month: "2026-05" };

describe("In and out", () => {
  it("names the widest month with the holiday pay its income row carried, and the ochre month", () => {
    render(<Ribbon data={month({ cashflow: RIBBON, cashflow_summary: SUMMARY })} />);

    expect(screen.getByText(/left you with money/)).toHaveTextContent(
      "11 of the 12 months left you with money. The widest was May 2026, with your vacation pay. The ochre area is a month that fell short.",
    );
  });

  it("opens the shown month's tooltip when 03 asks, until the pointer leaves the chart", () => {
    const data = month({ cashflow: RIBBON, cashflow_summary: SUMMARY });
    const { rerender } = render(<Ribbon data={data} opened={0} />);
    expect(screen.queryByText("net")).toBeNull();
    rerender(<Ribbon data={data} opened={1} />);
    expect(screen.getByText("net")).toBeInTheDocument();
    expect(screen.getByText(formatMonthLabel(RIBBON[11]!.month))).toBeInTheDocument();
    fireEvent.pointerLeave(document.querySelector(".cursor-crosshair")!);
    expect(screen.queryByText("net")).toBeNull();
  });

  it("says nothing about holiday pay when the income row did not", () => {
    const plain = RIBBON.map((p) => ({ ...p, income_extra: null }));
    render(<Ribbon data={month({ cashflow: plain, cashflow_summary: SUMMARY })} />);

    const note = screen.getByText(/left you with money/);
    expect(note).toHaveTextContent("The widest was May 2026.");
    expect(note).not.toHaveTextContent(/vacation pay/);
  });

  it("leaves a withheld month undrawn rather than € 0 that fell short (#1581)", () => {
    // Every month kept €500 but March 2026, whose income a missing rate withheld.
    const withheld = RIBBON.map((p) => ({
      ...p,
      income: p.month === "2026-03" ? null : 3000,
      spent: 2500,
      over: p.month === "2026-03" ? null : 500,
      income_extra: null,
    }));
    const data = month({
      cashflow: withheld,
      cashflow_summary: { kept_months: 11, widest_month: null },
    });
    const { container } = render(<Ribbon data={data} />);

    const ochre = container.querySelector('path[fill="rgb(var(--c-insight-mark-soft))"]');
    expect(ochre).not.toBeNull();
    expect(ochre?.getAttribute("d") ?? "", "no ochre area").not.toMatch(/M/);
    const income = container.querySelector('path[stroke="rgb(var(--c-text-primary))"]');
    expect(income?.getAttribute("d")?.match(/M/g), "the income line breaks there").toHaveLength(2);
    expect(screen.getByText(/left you with money/)).toHaveTextContent(
      "11 of the 12 months left you with money. 1 month is not drawn: a currency in it has no exchange rate.",
    );
  });
});

const NET_WORTH = MONTHS.slice(-14).map((m, i) => ({ month: m, value: 100_000 + i * 1_000 }));

describe("Net worth", () => {
  it("shows the value at the shown month and the change over the twelve months up to it", () => {
    render(
      <NetWorth
        data={month({
          net_worth: NET_WORTH,
          net_worth_high: { month: "2026-09", value: 113_000 },
          net_worth_change: { value: 12_000, since: "2025-09", full: true },
        })}
      />,
    );

    expect(screen.getByText("€113,000")).toBeInTheDocument();
    expect(
      screen.getByText("+€12,000 in the twelve months through September 2026."),
    ).toBeInTheDocument();
    expect(screen.getByText("highest · €113,000")).toBeInTheDocument();
  });

  it("measures from the first snapshot when there are not twelve months before the shown one", () => {
    render(
      <NetWorth
        data={month({
          month: "2026-06",
          net_worth: NET_WORTH,
          net_worth_change: { value: 10_000, since: "2025-08", full: false },
        })}
      />,
    );

    expect(screen.getByText("€110,000")).toBeInTheDocument();
    expect(screen.getByText("+€10,000 since August 2025.")).toBeInTheDocument();
  });
});

/* A MONTH WITHOUT A RATE IS NOT € 0 (#1748). Since #1581 the server sends it as null; Over the years
   drew it on y(0) and All at once gave it the palest cell, which says "far below normal". */
describe("a month a missing rate left unmeasured", () => {
  const WITHHELD = MONTHS.indexOf("2026-05");
  const withheld = month({
    categories: CATEGORIES.map((c) =>
      c.id === "c_fun" ? { ...c, values: c.values.map((v, i) => (i === WITHHELD ? null : v)) } : c,
    ),
  });

  it("breaks the year's line there instead of drawing it at zero", () => {
    const { container } = render(
      <Years
        data={withheld}
        row={ROW}
        selected="c_fun"
        view="years"
        onSelect={vi.fn()}
        onView={vi.fn()}
        onPickMonth={vi.fn()}
      />,
    );
    const d = container.querySelector('path[stroke-width="2.6"]')!.getAttribute("d")!;
    expect(d.match(/M/g), "one line before the gap and one after it").toHaveLength(2);
    expect(
      d.match(/[ML]/g),
      "the eight measured months of 2026, the withheld one left out",
    ).toHaveLength(8);
  });

  it("gives its grid cell no ink, and its label a dash", () => {
    render(
      <Years
        data={withheld}
        row={ROW}
        selected="c_fun"
        view="all"
        onSelect={vi.fn()}
        onView={vi.fn()}
        onPickMonth={vi.fn()}
      />,
    );
    const cells = document.querySelectorAll('[data-unmeasured="true"]');
    expect(cells).toHaveLength(1);
    expect(cells[0]!.getAttribute("aria-label")).toContain("—");
    expect((cells[0] as HTMLElement).style.backgroundColor).toBe("transparent");
  });
});
