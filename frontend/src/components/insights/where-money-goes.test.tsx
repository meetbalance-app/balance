import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, within } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type {
  InsightsYears,
  InsightsYearsCell,
  InsightsYearsLens,
  InsightsYearsRow,
} from "@/lib/types";
import { formatDecimal, formatEur } from "@/lib/utils";

/**
 * The table "Where your money goes" (#1663) against her §4: the three lenses, the colour steps as
 * the server sent them, the running year muted, a dash for a year without spending, the seven
 * largest then Other, the prices button that changes what is shown and never what is compared, the
 * rows under the table, and a name that opens Over the years. Every figure here is the fixture's:
 * the component formats and places, and that is what is measured.
 */

const m = vi.hoisted(() => ({
  views: {} as Partial<Record<string, unknown>>,
  calls: [] as [string, number | undefined][],
}));

vi.mock("@/hooks/use-api", () => ({
  useInsightsYears: (lens: string, end?: number) => {
    m.calls.push([lens, end]);
    return { data: m.views[`${lens}:${end ?? ""}`] ?? m.views[lens], isError: false };
  },
}));
vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const { WhereMoneyGoes } = await import("./where-money-goes");

const YEARS = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026];

function cell(over: Partial<InsightsYearsCell> = {}): InsightsYearsCell {
  return {
    exists: true,
    empty: false,
    shown: 1000,
    real: 1100,
    deviation: 0,
    step: 0,
    running: false,
    partial: false,
    ...over,
  };
}

function row(id: string, name: string | null, cells: InsightsYearsCell[]): InsightsYearsRow {
  return {
    id,
    name,
    family_id: null,
    family_name: null,
    cells,
    spark: YEARS.slice(0, 7).map((year, i) => ({ year, value: 900 + i * 20 })),
  };
}

/** Seven cells for the full years and the running one, muted and uncoloured, last. */
function yearCells(
  overrides: Record<number, Partial<InsightsYearsCell>> = {},
): InsightsYearsCell[] {
  return YEARS.map((year) =>
    cell(
      year === 2026
        ? { running: true, step: null, deviation: null, shown: 750, real: 750, ...overrides[year] }
        : overrides[year],
    ),
  );
}

const NAMES = [
  ["cat_housing", "Housing"],
  ["cat_groceries", "Groceries"],
  ["cat_transport", "Transport"],
  ["cat_dining", "Eating out"],
  ["cat_shopping", "Shopping"],
  ["cat_health", "Health"],
  ["cat_sport", "Sport"],
  ["cat_travel", "Travel"],
  ["cat_education", "Education"],
] as const;

function yearView(over: Partial<InsightsYears> = {}): InsightsYears {
  const groceries = row(
    "cat_groceries",
    "Groceries",
    yearCells({
      2023: { shown: 6480, real: 7012.3, deviation: 0.08, step: 1 },
      2024: { shown: 7900, real: 8200, deviation: 0.2, step: 2 },
      2019: { empty: true, shown: null, real: null, deviation: null, step: null },
    }),
  );
  const all = NAMES.map(([id, name]) =>
    id === "cat_groceries" ? groceries : row(id, name, yearCells()),
  );
  const foot = (value: number) => YEARS.map(() => ({ shown: value, real: value * 1.1 }));
  return {
    base_currency: "EUR",
    lens: "year",
    years: YEARS,
    full_years: YEARS.slice(0, 7),
    running_year: 2026,
    through_month: 9,
    partial_year: null,
    partial_from: null,
    columns: YEARS,
    window: YEARS,
    shown_year: null,
    nav: { prev: 2019, next: null },
    colour: true,
    prices: { year: 2026, available: true },
    rows: [...all.slice(0, 7), row("rest", null, yearCells({ 2023: { shown: 321, real: 350 } }))],
    all_rows: all,
    foot: {
      spent: foot(40000),
      income: foot(52000),
      over: foot(12000),
      savings_rate: YEARS.map(() => ({ shown: 23.1, real: null })),
    },
    ...over,
  };
}

function render(
  lens: InsightsYearsLens = "year",
  view: InsightsYears = yearView(),
  pointed: string | null = null,
  selected: string | null = "cat_groceries",
) {
  m.views[lens] = view;
  const onOpen = vi.fn();
  const onPickYear = vi.fn();
  const onPoint = vi.fn();
  renderWithI18n(
    <WhereMoneyGoes
      selected={selected}
      onOpen={onOpen}
      ends={[2019, 2025]}
      onPickYear={onPickYear}
      pointed={pointed}
      onPoint={onPoint}
    />,
  );
  return { onOpen, onPickYear, onPoint };
}

const cellNamed = (label: RegExp) => screen.getByLabelText(label);

afterEach(() => {
  cleanup();
  m.views = {};
  m.calls = [];
});

describe("Where your money goes (#1663)", () => {
  it("shows each year's figure without a unit, and the running year muted with its months", () => {
    render();
    expect(screen.getByRole("heading", { name: "Where your money goes" })).toBeTruthy();
    expect(screen.getByText("What you spent each year, in the base currency.")).toBeTruthy();
    expect(screen.getByText("2019–2026")).toBeTruthy();
    expect(screen.getByText(/^up to /)).toBeTruthy();
    const figure = cellNamed(/^Groceries, 2023:/);
    expect(figure.textContent).toBe(formatDecimal(6480, 0));
    const running = cellNamed(/^Groceries, 2026 up to /);
    expect(running.className).toContain("text-text-muted");
    expect(running.className).not.toMatch(/bg-insight-mark-soft|bg-text-primary/);
  });

  it("colours a cell by the step the server sent, and says it in words", () => {
    render();
    const up = cellNamed(/^Groceries, 2023:/);
    expect(up.className).toContain("bg-insight-mark-soft/20");
    expect(up.getAttribute("aria-label")).toBe(
      `Groceries, 2023: ${formatEur(6480, "sum")} · 8% above your average`,
    );
    expect(up.getAttribute("tabindex")).toBe("0");
    expect(cellNamed(/^Groceries, 2024:/).className).toContain("bg-insight-mark-soft/[0.42]");
    expect(cellNamed(/^Groceries, 2020:/).getAttribute("aria-label")).toContain("as on average");
  });

  it("writes a dash, uncoloured, for a year without spending", () => {
    render();
    const empty = cellNamed(/^Groceries, 2019:/);
    expect(empty.textContent).toBe("–");
    expect(empty.getAttribute("aria-label")).toBe("Groceries, 2019: no spending yet");
    expect(empty.className).not.toMatch(/bg-insight-mark-soft|bg-text-primary/);
  });

  it("lists the seven largest and Other, and Other opens every category", () => {
    render();
    const names = () =>
      screen
        .getAllByRole("button", {
          name: /^(Housing|Groceries|Transport|Eating out|Shopping|Health|Sport|Travel|Education|Other)$/,
        })
        .map((b) => b.textContent);
    expect(names()).toEqual([
      "Housing",
      "Groceries",
      "Transport",
      "Eating out",
      "Shopping",
      "Health",
      "Sport",
      "Other",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Other" }));
    expect(names()).toContain("Education");
    expect(names()).not.toContain("Other");
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.getByRole("button", { name: "All 9 categories" })).toBeTruthy();
  });

  it("opens a category in Over the years from its name", () => {
    const { onOpen } = render();
    fireEvent.click(screen.getByRole("button", { name: "Groceries" }));
    expect(onOpen).toHaveBeenCalledWith("cat_groceries");
    expect(screen.getByRole("button", { name: "Groceries" }).className).toContain("font-semibold");
  });

  it("shows prices of now only when asked, and keeps the colour", () => {
    render();
    const button = screen.getByRole("button", { name: "In prices of 2026" });
    expect(button.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(button);
    const up = cellNamed(/^Groceries, 2023:/);
    expect(up.textContent).toBe(formatDecimal(7012.3, 0));
    expect(up.className).toContain("bg-insight-mark-soft/20");
  });

  /* #1984: past the index's last month the running months count at its value, and the button
     says which month that is rather than letting "prices of 2026" pass for more. Since #2130 its
     label names that month too (B9a), not only its title. */
  it("says on the prices button the month the index ends, when it ends before today", () => {
    render("year", yearView({ prices: { year: 2026, available: true, through: "2026-08" } }));
    expect(screen.queryByRole("button", { name: "In prices of 2026" })).toBeNull();
    const button = screen.getByRole("button", { name: "In prices of August 2026" });
    expect(button.getAttribute("title")).toBe(
      "The price index runs to August 2026; the months after it count at its value",
    );
  });

  it("gives the prices button no such line when the index reaches this month", () => {
    render();
    expect(screen.getByRole("button", { name: "In prices of 2026" }).getAttribute("title")).toBe(
      null,
    );
  });

  it("puts out, in, left and the savings rate under the table", () => {
    render();
    for (const label of ["Out", "In", "Kept", "Savings rate"]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    expect(screen.getAllByText(`${formatDecimal(23.1, 1)}%`)).toHaveLength(8);
  });

  it("switches off the prices button in the income lens, which shows shares", () => {
    const income = yearView({
      lens: "income",
      rows: [row("cat_groceries", "Groceries", yearCells({ 2023: { shown: 12.4, real: null } }))],
      all_rows: [
        row("cat_groceries", "Groceries", yearCells({ 2023: { shown: 12.4, real: null } })),
      ],
      foot: {
        spent: YEARS.map(() => ({ shown: 70, real: null })),
        over: YEARS.map(() => ({ shown: 30, real: null })),
      },
    });
    m.views.year = yearView();
    render("income", income);
    fireEvent.click(screen.getByRole("button", { name: "Of your income" }));
    expect(m.calls.at(-1)).toEqual(["income", undefined]);
    const button = screen.getByRole("button", { name: "In prices of 2026" });
    expect(button).toHaveProperty("disabled", true);
    expect(button.getAttribute("title")).toBe("A share does not change with prices");
    expect(cellNamed(/^Groceries, 2023:/).textContent).toBe(formatDecimal(12.4, 1));
    expect(screen.queryByText("In")).toBeNull();
    expect(screen.queryByText("Savings rate")).toBeNull();
  });

  it("steps through the years with the server's arrows", () => {
    render();
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    expect(m.calls.at(-1)).toEqual(["year", 2019]);
    expect(screen.getByRole("button", { name: "Later years" })).toHaveProperty("disabled", true);
  });

  it("shows twelve months of one year in the month lens", () => {
    const months = Array.from({ length: 12 }, (_, i) => i + 1);
    const monthCells = months.map((month) =>
      month > 9
        ? cell({ exists: false, shown: null, real: null, step: null, deviation: null })
        : cell(month === 7 ? { shown: 300, real: 300, deviation: 0.5, step: 2 } : {}),
    );
    const view = yearView({
      lens: "month",
      columns: months,
      window: [],
      shown_year: 2025,
      nav: { prev: 2024, next: 2026 },
      rows: [row("cat_groceries", "Groceries", monthCells)],
      all_rows: [row("cat_groceries", "Groceries", monthCells)],
      foot: { spent: months.map(() => ({ shown: 3000, real: 3100 })) },
    });
    m.views.year = yearView();
    render("month", view);
    fireEvent.click(screen.getByRole("button", { name: "Per month" }));
    expect(
      screen.getByText("What you spent each month in 2025, in the base currency."),
    ).toBeTruthy();
    const july = cellNamed(/^Groceries, July 2025:/);
    expect(july.className).toContain("bg-insight-mark-soft/[0.42]");
    expect(july.getAttribute("aria-label")).toContain("50% above other years in July");
    fireEvent.click(screen.getByRole("button", { name: "Previous year" }));
    expect(m.calls.at(-1)).toEqual(["month", 2024]);
  });

  /* Her answer of 28 September, §1a: a ledger begun in June 2019 makes 2019 a part of a year, and
     it is treated as the running year is — muted, never coloured, its head saying since when. */
  it("mutes the half first year and heads it with the month the ledger began", () => {
    const half = yearCells({ 2019: { partial: true, step: null, deviation: null, shown: 3100 } });
    render(
      "year",
      yearView({
        partial_year: 2019,
        partial_from: 6,
        rows: [row("cat_groceries", "Groceries", half)],
        all_rows: [row("cat_groceries", "Groceries", half)],
      }),
    );
    expect(screen.getByText("from Jun")).toBeTruthy();
    const first = cellNamed(/^Groceries, 2019 from June:/);
    expect(first.className).toContain("text-text-muted");
    expect(first.className).not.toMatch(/bg-insight-mark-soft|bg-text-primary/);
    const outRow = screen.getByText("Out").closest('[role="row"]')!;
    const outCells = [...outRow.querySelectorAll('[role="cell"]')];
    expect(outCells[0]!.className).toContain("text-text-muted"); // 2019
    expect(outCells[1]!.className).toContain("text-text-primary"); // 2020
  });

  /* Her answer of 28 September, §2: the running month is muted like the running year, its foot too. */
  it("mutes the running month's foot in the month lens", () => {
    const months = Array.from({ length: 12 }, (_, i) => i + 1);
    const cells = months.map((month) =>
      month > 9
        ? cell({ exists: false, shown: null, real: null, step: null, deviation: null })
        : cell(month === 9 ? { running: true, step: null, deviation: null } : {}),
    );
    const view = yearView({
      lens: "month",
      columns: months,
      window: [],
      shown_year: 2026,
      nav: { prev: 2025, next: null },
      rows: [row("cat_groceries", "Groceries", cells)],
      all_rows: [row("cat_groceries", "Groceries", cells)],
      foot: { spent: months.map((mo) => ({ shown: mo > 9 ? null : 3000, real: null })) },
    });
    m.views.year = yearView();
    render("month", view);
    fireEvent.click(screen.getByRole("button", { name: "Per month" }));
    const outCells = [
      ...screen.getByText("Out").closest('[role="row"]')!.querySelectorAll('[role="cell"]'),
    ];
    expect(outCells[8]!.className).toContain("text-text-muted"); // September, running
    expect(outCells[7]!.className).toContain("text-text-primary"); // August
  });

  it("is a table to a screen reader, rows and cells, the legend outside it", () => {
    render();
    const table = screen.getByRole("table");
    expect(table.getAttribute("aria-label")).toBe(
      "What you spent each year, in the base currency.",
    );
    expect(screen.getByRole("rowheader", { name: "Groceries" })).toBeTruthy();
    expect(screen.getAllByRole("columnheader").length).toBe(YEARS.length + 2);
    expect(table.textContent).not.toContain("Within 3%");
  });

  it("explains the missing colour under two full years", () => {
    render("year", yearView({ colour: false }));
    expect(
      screen.getByText("With two full years you will see here how they differ from each other."),
    ).toBeTruthy();
  });

  it("draws nothing without a single category", () => {
    const { container } = renderWithI18n(<div />);
    m.views.year = yearView({ rows: [], all_rows: [] });
    renderWithI18n(
      <WhereMoneyGoes
        selected={null}
        onOpen={() => undefined}
        ends={null}
        onPickYear={() => undefined}
        pointed={null}
        onPoint={() => undefined}
      />,
      { container },
    );
    expect(within(container).queryByRole("heading")).toBeNull();
  });
});

describe("The table and How it shifts (#1664)", () => {
  it("dots the two compared years and sends a clicked year head to the slope", () => {
    const { onPickYear } = render();
    const head = (year: number) => screen.getByRole("button", { name: new RegExp(`^${year}`) });
    expect(head(2019).getAttribute("aria-pressed")).toBe("true");
    expect(head(2019).getAttribute("title")).toBe("In How it shifts");
    expect(head(2025).getAttribute("aria-pressed")).toBe("true");
    expect(head(2022).getAttribute("aria-pressed")).toBe("false");
    expect(head(2022).getAttribute("title")).toBe("Put this year in How it shifts");
    fireEvent.click(head(2022));
    expect(onPickYear).toHaveBeenCalledWith(2022);
  });

  /* Her answer of 28 September, §7: one category for the whole page, the chosen one at rest. */
  it("lights the row pointed at, the chosen one at rest, and reports a row pointed at here", () => {
    const { onPoint } = render();
    const rowOf = (name: string) => screen.getByRole("button", { name }).closest('[role="row"]')!;
    expect(rowOf("Groceries").className).toContain("bg-bg-elevated");
    expect(rowOf("Housing").className).not.toContain("bg-bg-elevated");
    fireEvent.mouseEnter(rowOf("Transport"));
    expect(onPoint).toHaveBeenLastCalledWith("cat_transport");
    fireEvent.mouseLeave(rowOf("Transport"));
    expect(onPoint).toHaveBeenLastCalledWith(null);
  });

  it("lights the row the slope points at", () => {
    render("year", yearView(), "cat_health");
    const rowOf = (name: string) => screen.getByRole("button", { name }).closest('[role="row"]')!;
    expect(rowOf("Health").className).toContain("bg-bg-elevated");
    expect(rowOf("Housing").className).not.toContain("bg-bg-elevated");
  });

  it("lights Other at rest when the chosen category is summed into it", () => {
    render("year", yearView(), null, "cat_education");
    const rowOf = (name: string) => screen.getByRole("button", { name }).closest('[role="row"]')!;
    expect(rowOf("Other").className).toContain("bg-bg-elevated");
    expect(rowOf("Housing").className).not.toContain("bg-bg-elevated");
  });

  it("has no year heads to click in the month lens", () => {
    const months = Array.from({ length: 12 }, (_, i) => i + 1);
    m.views.year = yearView();
    m.views.month = yearView({
      lens: "month",
      columns: months,
      window: [],
      shown_year: 2025,
      rows: [
        row(
          "cat_groceries",
          "Groceries",
          months.map(() => cell()),
        ),
      ],
      all_rows: [
        row(
          "cat_groceries",
          "Groceries",
          months.map(() => cell()),
        ),
      ],
      foot: {},
    });
    render("year", yearView());
    fireEvent.click(screen.getByRole("button", { name: "Per month" }));
    expect(screen.queryByRole("button", { name: /^2025/ })).toBeNull();
  });
});
