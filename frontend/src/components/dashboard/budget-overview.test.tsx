/**
 * The Budgets card reads the envelope rows of the board (#1255, her ruling of 20 September 2026).
 *
 * Every figure with an envelope word on it — budgeted, spent, left — is the board's own: net of
 * refunds, the whole branch under a budgeted category, for TODAY'S month — the board's GET makes
 * the month's rows where they are missing, so the card asks for no month the board would not open
 * by itself (owner, 20 September 2026). These fixtures are BOARD ROWS, and several are built so
 * that a card summing its own rows would print a different number from the board's foot — which
 * is the defect the card had.
 */
import type { ReactNode } from "react";

import { fireEvent } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import type { BudgetEnvelopeBoard, BudgetEnvelopeItem } from "@/lib/types";
import { NOT_MEASURED, formatEur } from "@/lib/utils";

import { BudgetOverview } from "./budget-overview";
import { CardDrawerProvider } from "@/components/ui/card-drawer";

/**
 * The sub-drawers are PATTERN C, and pattern C keeps ONE open drawer for the whole dashboard —
 * so the card needs the provider that holds that state, exactly as the real tree gives it. A
 * card rendered without it simply never opens, which is what these tests caught.
 */
function renderCard() {
  return render(
    <CardDrawerProvider>
      <BudgetOverview />
    </CardDrawerProvider>,
  );
}

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(""),
  // The card opens its dialog from `/?plan=budgets` (#909); the hook behind that asks for a router.
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  // The Set budgets dialog the card mounts reads the category list and the board's suggestions
  // (#1977); the card itself reads neither.
  useCategories: vi.fn(() => ({ data: [], isLoading: false })),
  usePlanSuggestions: vi.fn(() => ({ data: undefined })),
  useUpdateCategory: vi.fn(),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
}));

/** Today's month, whatever the dashboard period says: the only board month the card may ask for. */
const MONTH = monthKeyOf(installationToday());

/** One board row. Available is derived exactly as the server derives it unless the test says. */
function envelope(over: Partial<BudgetEnvelopeItem> & { category_id: string }): BudgetEnvelopeItem {
  const opening = over.opening_balance ?? 0;
  const budgeted = over.budgeted_amount ?? 0;
  const spent = over.spent_amount ?? 0;
  return {
    envelope_id: `env_${over.category_id}`,
    month_key: MONTH,
    category_name: over.category_id,
    category_color: null,
    category_icon: null,
    parent_id: null,
    parent_name: null,
    rollover_enabled: false,
    status: "open",
    opening_balance: opening,
    budgeted_amount: budgeted,
    spent_amount: spent,
    available_amount: opening + budgeted - spent,
    target_amount: null,
    target_type: null,
    target_date: null,
    target_due_day: null,
    target_snoozed_month: null,
    note: null,
    target_needed: 0,
    suggested_allocation: 0,
    planned_amount: 0,
    refunded_amount: 0,
    own_spent_gross: Math.max(0, spent),
    branch_lines: [],
    planned_count: 0,
    planned_unmeasured: false,
    planned_charges: [],
    planned_next_date: null,
    expected_end_of_month: null,
    ...over,
  } as BudgetEnvelopeItem;
}

/** A board whose totals are the rows' unless the test hands it others — see the foot test. */
function board(
  items: BudgetEnvelopeItem[],
  over: Partial<BudgetEnvelopeBoard> = {},
): BudgetEnvelopeBoard {
  return {
    month_key: MONTH,
    items,
    hidden: [],
    total_budgeted: items.reduce((s, i) => s + i.budgeted_amount, 0),
    total_spent: items.reduce((s, i) => s + (i.spent_amount ?? NaN), 0),
    total_available: items.reduce((s, i) => s + (i.available_amount ?? NaN), 0),
    ready_to_assign: null,
    accounts_total: null,
    as_of: null,
    total_to_target: null,
    total_overspent: items.reduce((s, i) => s + Math.max(0, -(i.available_amount ?? NaN)), 0),
    month_cost: 0,
    expected_income: null,
    total_spent_trace: null,
    ...over,
  } as BudgetEnvelopeBoard;
}

type Query = { data?: BudgetEnvelopeBoard; isLoading?: boolean; isError?: boolean };

/** The board answers for today's month; any other key gets nothing, as a read that wrote would. */
function mockBoards(current: Query): void {
  vi.mocked(useApi.useBudgetEnvelopes).mockImplementation(
    (monthKey?: string) =>
      ({
        data: undefined,
        isLoading: false,
        isFetching: false,
        isError: false,
        refetch: vi.fn(),
        dataUpdatedAt: 0,
        ...(monthKey === MONTH ? current : {}),
      }) as never,
  );
  vi.mocked(useApi.useUpdateCategory).mockReturnValue({ mutate: vi.fn() } as never);
}

/**
 * The ROW's amount, which is 13px. A bare `span.num` finds the card's 30px headline figure first —
 * and an earlier version of this file did, so its boundary assertion passed by reading an element
 * the boundary does not touch.
 */
function rowAmountInk(container: HTMLElement): string {
  const row = [...container.querySelectorAll<HTMLElement>("span.num")].find((el) =>
    el.className.includes("text-[13px]"),
  );
  return row?.className ?? "(no row amount rendered)";
}

/** The 30px answer figure — the first `num tabular` span; the rows' amounts are `num text-[13px]`. */
function headline(container: HTMLElement): string {
  return container.querySelector("span.num.tabular")?.textContent ?? "(no headline rendered)";
}

describe("BudgetOverview reads the board", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  /**
   * A READ THAT WRITES IS ASKED ONCE, FOR ONE MONTH. `GET /budgets/envelopes` makes the month's
   * rows where they are missing, and a row made for an earlier month moves that category's
   * running balance. So the card asks for today's month and nothing else — not the period's end,
   * not the month before for a "previous month" line.
   */
  it("asks the board for today's month only, whatever the dashboard period", () => {
    mockBoards({ data: board([]) });
    renderCard();
    const asked = vi.mocked(useApi.useBudgetEnvelopes).mock.calls.map((c) => c[0]);
    expect(new Set(asked)).toEqual(new Set([MONTH]));
  });

  it("renders an error state with retry on API failure", () => {
    mockBoards({ isError: true });
    renderCard();
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  // The empty state says what to DO, not that none was found — this is one of her `doe` cards,
  // so the sentence names the first category to start with. And it never prints a 30px zero,
  // because zero is a measurement and empty is an absence.
  it("renders the empty state when the board has no envelopes", () => {
    mockBoards({ data: board([]) });
    renderCard();
    expect(screen.getByText(/start with one category/i)).toBeInTheDocument();
    expect(screen.queryByText(/€\s?0[.,]00/)).not.toBeInTheDocument();
  });

  it("renders a row with nothing assigned and no NaN", () => {
    // An envelope with a ceiling of zero and a booking on it: the percentage has no denominator.
    mockBoards({
      data: board([
        envelope({ category_id: "cat_groceries", category_name: "Boodschappen", spent_amount: 12 }),
      ]),
    });
    renderCard();
    expect(screen.getByText("Boodschappen")).toBeInTheDocument();
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
  });

  it("shows an envelope that spent nothing, as the board does (D9)", () => {
    mockBoards({
      data: board([
        envelope({ category_id: "cat_sports", category_name: "Sport", budgeted_amount: 100 }),
      ]),
    });
    renderCard();
    expect(screen.getByText("Sport")).toBeInTheDocument();
    expect(screen.getByTestId("budget-budget-value-cat_sports").textContent).toContain(
      formatEur(100, "row"),
    );
  });

  /**
   * THE FOOT IS THE BOARD'S, NOT A SUM OF THE ROWS. The board withholds its Spent total when a
   * held currency has no rate, and states it otherwise; a card adding up its own rows would print a
   * number in both cases. The fixture's rows sum to 200 and the board says 999, on purpose.
   */
  it("prints the board's own Spent and Left totals rather than summing the rows", () => {
    mockBoards({
      data: board(
        [
          envelope({
            category_id: "a",
            category_name: "Alpha",
            budgeted_amount: 300,
            spent_amount: 120,
          }),
          envelope({
            category_id: "b",
            category_name: "Bravo",
            budgeted_amount: 200,
            spent_amount: 80,
          }),
        ],
        { total_spent: 999, total_available: 77 },
      ),
    });
    const { container } = renderCard();
    expect(headline(container)).toBe(formatEur(999, "sum"));
    expect(headline(container), "the rows' own sum, which the card must not print").not.toBe(
      formatEur(200, "sum"),
    );
    expect(container.textContent).toContain(`${formatEur(77, "row")} left`);
    // The ceilings ARE summed over the rows — that figure has no foot on the board.
    expect(
      Number(screen.getByTestId("budget-total-budget").getAttribute("data-value")),
    ).toBeCloseTo(500, 2);
  });

  it("prints the dash when the board withheld its Spent total", () => {
    mockBoards({
      data: board(
        [
          envelope({
            category_id: "a",
            category_name: "Alpha",
            budgeted_amount: 300,
            spent_amount: 120,
          }),
        ],
        { total_spent: null, total_available: null },
      ),
    });
    const { container } = renderCard();
    expect(headline(container)).toBe(NOT_MEASURED);
    expect(container.textContent).toContain(`${NOT_MEASURED} left`);
  });

  it("withholds what stayed inside the ceilings when one envelope's spend is withheld (#1954)", () => {
    /* `sumOrNull` withholds the sum the moment one row is withheld, and a `?? 0` behind it read
       the withheld spend as nothing inside its ceiling: the legend said € 120 inside and the gold
       drew 24 % of a month whose other envelope nobody could convert. A withheld figure has no
       width, and the dash says why. */
    mockBoards({
      data: board(
        [
          envelope({
            category_id: "a",
            category_name: "Alpha",
            budgeted_amount: 300,
            spent_amount: 120,
          }),
          envelope({
            category_id: "b",
            category_name: "Bravo",
            budgeted_amount: 200,
            spent_amount: null,
            available_amount: null,
          }),
        ],
        { total_spent: null, total_available: null },
      ),
    });
    const { container } = renderCard();
    const legend = [...container.querySelectorAll("span")].find((el) =>
      el.textContent?.startsWith("inside the ceilings"),
    );
    expect(legend?.querySelector("b")?.textContent).toBe(NOT_MEASURED);
    const bar = container.querySelector('[data-vorm="baan onder"]');
    expect(bar, "the bar still stands on the ceilings, which were measured").not.toBeNull();
    expect(bar?.querySelectorAll("i")).toHaveLength(0);
  });

  /**
   * EXACTLY 100% IS SPENT, NOT OVERSPENT (#459) — the board's own sign: available below zero.
   * Both ends of the boundary, because a test at 100 alone would pass on an implementation that
   * never colours anything. Selected by class, not by text: the row format drops the cents, so 400
   * and 400.04 both render the same string.
   */
  it("leaves the ink alone at exactly the ceiling and takes it a cent past it", () => {
    const at = (spent: number) =>
      board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 400,
          spent_amount: spent,
        }),
      ]);

    mockBoards({ data: at(400) });
    const exactly = renderCard();
    expect(rowAmountInk(exactly.container), "spent to the cent is spent, not overspent").toContain(
      "text-text-primary",
    );
    exactly.unmount();

    mockBoards({ data: at(400.04) });
    const over = renderCard();
    expect(
      rowAmountInk(over.container),
      "a cent past the ceiling is over, or this test would pass on a card that never colours",
    ).toContain("text-expense");
  });

  it("keeps the ordinary ink on a net figure below zero, and its minus (#1236, D10)", () => {
    // More came back than went out: Spent is −12, available 112. Not an expense, not a warning.
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 100,
          spent_amount: -12,
          refunded_amount: 30,
          own_spent_gross: 18,
        }),
      ]),
    });
    const { container } = renderCard();
    expect(rowAmountInk(container)).toContain("text-text-primary");
    expect(container.textContent).toContain(formatEur(-12, "row"));
    // And the bar has no width for a negative figure — it stands at 0.
    expect(parseFloat(screen.getByTestId("budget-bar-fill-cat_groceries").style.width)).toBe(0);
  });

  it("consolidates budgeted children of an unbudgeted parent into one group row", () => {
    const fixed = { parent_id: "cat_fixed_costs", parent_name: "Vaste Lasten" };
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_energy",
          category_name: "Gas/Water/Licht",
          budgeted_amount: 250,
          spent_amount: 16,
          ...fixed,
        }),
        envelope({
          category_id: "cat_telecom",
          category_name: "Telefoon & Internet",
          budgeted_amount: 175,
          spent_amount: 4,
          ...fixed,
        }),
        envelope({
          category_id: "cat_subscriptions",
          category_name: "Abonnementen",
          budgeted_amount: 100,
          spent_amount: 26,
          ...fixed,
        }),
      ]),
    });
    renderCard();
    expect(screen.getAllByText("Vaste Lasten")).toHaveLength(1);
    expect(screen.getByText("(3)")).toBeInTheDocument();
  });

  it("measures a child in the drawer against its own ceiling, carried in included (D3)", () => {
    const fixed = { parent_id: "cat_fixed_costs", parent_name: "Vaste Lasten" };
    mockBoards({
      data: board([
        // Ceiling 1900 = 100 carried in + 1800 assigned; 1600 of it spent → 84.21%.
        envelope({
          category_id: "cat_housing",
          category_name: "Huur & Hypotheek",
          opening_balance: 100,
          budgeted_amount: 1800,
          spent_amount: 1600,
          ...fixed,
        }),
        envelope({
          category_id: "cat_insurance",
          category_name: "Verzekeringen",
          budgeted_amount: 1100,
          spent_amount: 1000,
          ...fixed,
        }),
      ]),
    });
    renderCard();

    fireEvent.click(screen.getByRole("button", { name: /Vaste Lasten/ }));

    // A CHILD WITH ITS OWN CEILING SHOWS IT. Her rule: "sub-rows have their own ceiling as the
    // denominator, not the parent's — otherwise an overrun of 380% reads as 100%."
    expect(screen.getByTestId("budget-budget-value-cat_housing").textContent).toContain(
      formatEur(1900, "row"),
    );
    expect(parseFloat(screen.getByTestId("budget-bar-fill-cat_housing").style.width)).toBeCloseTo(
      84.21,
      1,
    );
    expect(screen.getByTestId("budget-budget-value-cat_insurance")).toBeInTheDocument();
    // The card's "of € X budgeted" is the ceilings of the rows the board has: 1900 + 1100.
    expect(
      Number(screen.getByTestId("budget-total-budget").getAttribute("data-value")),
    ).toBeCloseTo(3000, 2);
  });

  /**
   * THE DRAWER ADDS UP TO THE ROW (the owner's rule: a drawer that does not is a visible error).
   * One line per subcategory, gross; "directly on" for the category's own bookings; "back" for the
   * refund — and own + lines − back is the row's net Spent.
   */
  it("opens a branch drawer under a budgeted category with subcategories, and it adds up", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 300,
          spent_amount: 152,
          refunded_amount: 12,
          own_spent_gross: 44,
          branch_lines: [
            { category_id: "cat_supermarket", category_name: "Supermarkt", spent_gross: 120 },
          ],
        }),
      ]),
    });
    renderCard();

    expect(screen.queryByTestId("budget-branch-drawer")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Boodschappen/ }));

    const drawer = screen.getByTestId("budget-branch-drawer");
    expect(drawer.textContent).toContain("Supermarkt");
    expect(drawer.textContent).toContain(formatEur(120, "row"));
    expect(drawer.textContent).toContain("directly on Boodschappen");
    expect(drawer.textContent).toContain(formatEur(44, "row"));
    expect(drawer.textContent).toContain("back");
    expect(drawer.textContent).toContain(formatEur(-12, "row"));
    expect(120 + 44 - 12, "own + lines − back = the row's net Spent").toBe(152);
  });

  it("leaves a leaf envelope as a plain row that drills down, not a drawer", () => {
    const onDrilldown = vi.fn();
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_sports",
          category_name: "Sport",
          budgeted_amount: 100,
          spent_amount: 40,
        }),
      ]),
    });
    render(
      <CardDrawerProvider>
        <BudgetOverview onDrilldownCategory={onDrilldown} />
      </CardDrawerProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /Sport/ }));
    // With the month the card read its board for (#2825, DRL-4), not the page's.
    const boardMonth = vi.mocked(useApi.useBudgetEnvelopes).mock.calls.at(-1)?.[0];
    expect(onDrilldown).toHaveBeenCalledWith("cat_sports", boardMonth);
    expect(screen.queryByTestId("budget-branch-drawer")).not.toBeInTheDocument();
  });

  it("names this month's envelopes beside the figure, as a link to the board (#909)", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 200,
          spent_amount: 120,
        }),
      ]),
    });
    renderCard();
    const link = screen.getByRole("link", { name: "this month · Envelopes" });
    expect(link.getAttribute("href")).toBe("/budgets");
  });
});

describe("the row's tooltip", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("says what came back, what is left and what was carried in", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          opening_balance: 20,
          budgeted_amount: 300,
          spent_amount: 188,
          refunded_amount: 12,
          own_spent_gross: 200,
        }),
      ]),
    });
    renderCard();

    const row = screen.getByText("Boodschappen").closest("div.select-none");
    expect(row).not.toBeNull();
    fireEvent.mouseEnter(row as Element);

    expect(screen.getByText("back").nextElementSibling?.textContent).toBe(formatEur(-12, "row"));
    // Remaining is the envelope's own available — 20 + 300 − 188 — never a client subtraction of
    // spent from budgeted, which would say 112 and miss what was carried in.
    expect(screen.getByText("Remaining").nextElementSibling?.textContent).toBe(
      formatEur(132, "row"),
    );
    expect(screen.getByText(/of which .* from /).textContent).toContain(formatEur(20, "row"));
  });

  it("says nothing carried in on a group whose child's carry-in is withheld (#1850)", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_housing",
          category_name: "Huur",
          opening_balance: 100,
          budgeted_amount: 1000,
          spent_amount: 900,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
        envelope({
          category_id: "cat_energy",
          category_name: "Energie",
          opening_balance: null,
          budgeted_amount: 300,
          spent_amount: 200,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
      ]),
    });
    renderCard();
    const group = screen.getByRole("button", { name: /Vaste Lasten/ }).parentElement as HTMLElement;
    fireEvent.mouseEnter(group);
    expect(screen.getByText("Remaining")).toBeInTheDocument();
    expect(screen.queryByText(/of which .* from /)).toBeNull();
  });

  it("opens the same panel on a branch row and on a group row", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 500,
          spent_amount: 330,
          refunded_amount: 20,
          own_spent_gross: 50,
          branch_lines: [
            { category_id: "cat_supermarket", category_name: "Supermarkt", spent_gross: 300 },
          ],
        }),
        envelope({
          category_id: "cat_housing",
          category_name: "Huur",
          budgeted_amount: 1000,
          spent_amount: 900,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
        envelope({
          category_id: "cat_energy",
          category_name: "Energie",
          budgeted_amount: 300,
          spent_amount: 320,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
      ]),
    });
    const { container } = renderCard();

    // The branch row: its own envelope's figures — Available 170, back 20.
    const branch = screen.getByRole("button", { name: /Boodschappen/ })
      .parentElement as HTMLElement;
    fireEvent.mouseEnter(branch);
    expect(screen.getByText("Remaining").nextElementSibling?.textContent).toBe(
      formatEur(170, "row"),
    );
    expect(screen.getByText("back").nextElementSibling?.textContent).toBe(formatEur(-20, "row"));
    fireEvent.mouseLeave(branch);

    // The group row: the children summed — 1300 assigned, 1220 spent, 80 left, no refund line.
    const group = screen.getByRole("button", { name: /Vaste Lasten/ }).parentElement as HTMLElement;
    fireEvent.mouseEnter(group);
    expect(screen.getByText("Remaining").nextElementSibling?.textContent).toBe(
      formatEur(80, "row"),
    );
    expect(screen.queryByText("back")).not.toBeInTheDocument();
    expect(container.textContent).toContain(
      `${formatEur(1220, "row")} / ${formatEur(1300, "row")}`,
    );
  });

  /**
   * A WITHHELD REFUND IS THE DASH, NEVER 0 (#2107). The panel read a withheld `refunded_amount` as
   * 0: a group with one child's 20 back and one child's withheld said "back −€20", and a leaf hid
   * the line as if nothing had come back.
   */
  function withheldRefunds(): void {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_housing",
          category_name: "Huur",
          budgeted_amount: 1000,
          spent_amount: 900,
          refunded_amount: 20,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
        envelope({
          category_id: "cat_energy",
          category_name: "Energie",
          budgeted_amount: 300,
          spent_amount: 200,
          refunded_amount: null,
          parent_id: "cat_fixed",
          parent_name: "Vaste Lasten",
        }),
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 300,
          spent_amount: 188,
          refunded_amount: null,
        }),
      ]),
    });
    renderCard();
  }

  it("says the dash for what came back on a group where a child's refund is withheld", () => {
    withheldRefunds();
    const group = screen.getByRole("button", { name: /Vaste Lasten/ }).parentElement as HTMLElement;
    fireEvent.mouseEnter(group);
    // Before: "−€20", the one child's refund standing for the group's.
    expect(screen.getByText("back").nextElementSibling?.textContent).toBe(NOT_MEASURED);
  });

  it("says the dash for what came back on a leaf whose refund is withheld", () => {
    withheldRefunds();
    const leaf = screen.getByText("Boodschappen").closest("div.select-none") as HTMLElement;
    fireEvent.mouseEnter(leaf);
    // Before: no "back" line at all, as if nothing had come back.
    expect(screen.queryByText("back")?.nextElementSibling?.textContent).toBe(NOT_MEASURED);
  });
});

describe("the board's own identity on the card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  /**
   * TAKING BACK MORE THAN WAS ASSIGNED leaves a negative `budgeted_amount` on the board, and the
   * board's Available carries it. A card that floored that row's ceiling at zero printed
   * "of € 100 budgeted · € 20 over" with the total bar saying within — the two sides of one line
   * built from different terms. The ceilings are summed as the board states them.
   */
  it("sums the ceilings with their sign, as the board does", () => {
    mockBoards({
      data: board(
        [
          envelope({
            category_id: "a",
            category_name: "Alpha",
            budgeted_amount: 100,
            spent_amount: 50,
          }),
          envelope({
            category_id: "b",
            category_name: "Bravo",
            budgeted_amount: -50,
            spent_amount: 20,
          }),
        ],
        { total_spent: 70, total_available: -20 },
      ),
    });
    const { container } = renderCard();
    expect(
      Number(screen.getByTestId("budget-total-budget").getAttribute("data-value")),
    ).toBeCloseTo(50, 2);
    expect(container.textContent).toContain(`${formatEur(20, "row")} over`);
    // Bravo's row states its ceiling with the sign the board gave it.
    expect(screen.getByTestId("budget-budget-value-b").textContent).toContain(
      formatEur(-50, "row"),
    );
  });

  /**
   * OVER IS THE BOARD'S WORD, ON THE BAR TOO. An envelope with nothing assigned and one booking
   * is over — Available below zero — and its bar used to read a percentage of a zero ceiling: 0%,
   * an empty green track under a red figure and a red signal.
   */
  it("draws a full red bar for an envelope over with no ceiling at all", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_groceries",
          category_name: "Boodschappen",
          budgeted_amount: 0,
          spent_amount: 40,
        }),
      ]),
    });
    const { container } = renderCard();
    expect(rowAmountInk(container)).toContain("text-expense");
    const fill = screen.getByTestId("budget-bar-fill-cat_groceries");
    expect(parseFloat(fill.style.width)).toBe(100);
    // Two-part bar with the boundary at 0: the whole track is the overspend.
    const parts = fill.querySelectorAll("i");
    expect(parts.length).toBe(2);
    expect((parts[0] as HTMLElement).style.width).toBe("0%");
  });

  /**
   * A WITHHELD TERM WITHHOLDS THE SUM. One child whose spend has no rate arrives as null on the
   * wire; a group row that read it as 0 printed a measured-looking total in a calm ink over a
   * child that may well be over. The group prints the dash and decides nothing.
   */
  it("withholds a group's figures when one child's is withheld", () => {
    mockBoards({
      data: board(
        [
          envelope({
            category_id: "cat_housing",
            category_name: "Huur",
            budgeted_amount: 1000,
            spent_amount: 900,
            parent_id: "cat_fixed",
            parent_name: "Vaste Lasten",
          }),
          envelope({
            category_id: "cat_energy",
            category_name: "Energie",
            budgeted_amount: 300,
            spent_amount: null,
            available_amount: null,
            parent_id: "cat_fixed",
            parent_name: "Vaste Lasten",
          }),
        ],
        { total_spent: null, total_available: null },
      ),
    });
    renderCard();
    const groupRow = screen.getByRole("button", { name: /Vaste Lasten/ });
    expect(groupRow.textContent).toContain(NOT_MEASURED);
    expect(groupRow.textContent).not.toContain(formatEur(900, "row"));
    expect(groupRow.querySelector("span.num")?.className).toContain("text-text-primary");
  });

  /**
   * A PARENT WHOSE BUDGET MOVED DOWN keeps its row for the month (the board shows it, at zero),
   * while its budgeted child stands in a group under the same name. Two rows, two keys — the
   * group's drawer opens on its own key and the stale row stays a plain row.
   */
  it("keeps a stale parent row and the group under its name apart", () => {
    mockBoards({
      data: board([
        envelope({
          category_id: "cat_p",
          category_name: "Boodschappen",
          budgeted_amount: 0,
          spent_amount: 0,
        }),
        envelope({
          category_id: "cat_c",
          category_name: "Supermarkt",
          budgeted_amount: 200,
          spent_amount: 120,
          parent_id: "cat_p",
          parent_name: "Boodschappen",
        }),
      ]),
    });
    renderCard();
    expect(screen.getAllByText("Boodschappen")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /Boodschappen \(1\)/ }));
    expect(screen.getByTestId("budget-budget-value-cat_c").textContent).toContain(
      formatEur(200, "row"),
    );
  });
});
