/**
 * THE SAME TWO TOTALS ON BOTH SURFACES, for an envelope taken below zero (#1377).
 *
 * `docs/help/budgets-and-envelopes.md` promises that the phone's Budgets card carries "the same two
 * totals in the corner that a large screen prints at the top of its card". The desktop card sums
 * the ceilings AS THE BOARD STATES THEM — sign included — and floors only its bar; the phone
 * floored every ceiling at zero, so an envelope with more taken back than assigned counted as
 * nothing on the phone and as a negative on the desktop, and the two corners disagreed.
 *
 * Both cards are rendered here over ONE board, and the figures are compared as VALUES, not as
 * strings: the desktop prints Spent with the "sum" rounding and the phone with "row".
 */
import type { ReactNode } from "react";
import { within } from "@testing-library/react";
import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { monthKeyOf } from "@/lib/budget-month";
import type { BudgetEnvelopeBoard, BudgetEnvelopeItem } from "@/lib/types";
import { NOT_MEASURED, formatEur } from "@/lib/utils";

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

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: "authenticated" }) }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

/* Both cards read a handful of queries each; one stub answers for all of them, and the board —
   the one thing under test — is set below for both at once. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import { MobileDashboard } from "./mobile-dashboard";
import { BudgetOverview } from "@/components/dashboard/budget-overview";
import { CardDrawerProvider } from "@/components/ui/card-drawer";

const MONTH = monthKeyOf(new Date());

/** One board row, Available derived as the server derives it. */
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

const state = { board: undefined as BudgetEnvelopeBoard | undefined };

beforeEach(() => {
  state.board = undefined;
  vi.mocked(useApi.useBudgetEnvelopes).mockImplementation(
    () =>
      ({
        data: state.board,
        isLoading: false,
        isFetching: false,
        isError: false,
        refetch: vi.fn(),
        dataUpdatedAt: 0,
      }) as never,
  );
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, fallback: string) => fallback) as never,
  );
  vi.mocked(useApi.useCategories).mockReturnValue({ data: [], isLoading: false } as never);
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [{ id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" }],
    isLoading: false,
    isError: false,
  } as never);
});

function renderBoth() {
  const phone = render(<MobileDashboard />);
  const desktop = render(
    <CardDrawerProvider>
      <BudgetOverview />
    </CardDrawerProvider>,
  );
  return { phone: within(phone.container), desktop: desktop.container };
}

describe("the phone and the desktop Budgets cards over one board (#1377)", () => {
  it("print the same budgeted and spent totals, a negative ceiling counted with its sign", () => {
    state.board = board(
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
    );
    const { phone, desktop } = renderBoth();

    const phoneTotal = Number(phone.getByTestId("mobile-budget-total").getAttribute("data-value"));
    const desktopTotal = Number(
      within(desktop).getByTestId("budget-total-budget").getAttribute("data-value"),
    );
    expect(phoneTotal).toBeCloseTo(desktopTotal, 2);
    expect(phoneTotal, "the envelope below zero lowers the total, not zero").toBeCloseTo(50, 2);

    const phoneSpent = Number(phone.getByTestId("mobile-budget-spent").getAttribute("data-value"));
    expect(phoneSpent).toBeCloseTo(70, 2);
    expect(desktop.querySelector("span.num.tabular")?.textContent).toBe(
      formatEur(phoneSpent, "sum"),
    );

    // Bravo's row on the phone states its ceiling with the sign the board gave it.
    expect(
      phone.getByText(`${formatEur(20, "row")} / ${formatEur(-50, "row")}`),
    ).toBeInTheDocument();
  });

  it("both leave the corner out when the ceilings come to nothing above zero", () => {
    state.board = board([
      envelope({
        category_id: "b",
        category_name: "Bravo",
        budgeted_amount: -50,
        spent_amount: 20,
      }),
    ]);
    const { phone, desktop } = renderBoth();

    expect(within(desktop).queryByTestId("budget-total-budget")).toBeNull();
    expect(phone.queryByTestId("mobile-budget-total")).toBeNull();
    expect(phone.queryByTestId("mobile-budget-spent")).toBeNull();
    // The card itself still stands: the row is drawn, with its signed ceiling.
    expect(
      phone.getByText(`${formatEur(20, "row")} / ${formatEur(-50, "row")}`),
    ).toBeInTheDocument();
  });
});

describe("a withheld spend on the phone's Budgets card (#1850)", () => {
  it("states the dash over the ceiling and draws no bar", () => {
    state.board = board([
      envelope({
        category_id: "a",
        category_name: "Alpha",
        budgeted_amount: 100,
        spent_amount: 50,
      }),
      envelope({
        category_id: "b",
        category_name: "Bravo",
        budgeted_amount: 100,
        spent_amount: null,
        available_amount: null,
      }),
    ]);
    const phone = within(render(<MobileDashboard />).container);
    const bravo = phone.getByText(`${NOT_MEASURED} / ${formatEur(100, "row")}`).parentElement
      ?.parentElement;
    expect(bravo?.textContent).toContain("Bravo");
    expect(bravo?.querySelector(".h-2")).toBeNull();
  });
});
