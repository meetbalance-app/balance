/**
 * The budget card names the worst overspend, and a tie must not decide which one (#514).
 *
 * `worstOver` sorts on the board's own red — the most negative available — and takes `[0]`.
 * `sort` is stable, so two envelopes short by the same amount would leave the answer to the order
 * the board ARRIVED in. The card's signal sentence then named one of them, and which one was not
 * a decision anybody made.
 *
 * THE FIXTURE SEPARATES THE TWO ORDERINGS ON PURPOSE. The rows below carry DISTINCT ceilings, so
 * the list's own sort on ceiling is unambiguous and cannot be what moves; only the SHORTFALL ties.
 * A fixture that tied both would fail for a reason this test is not about.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { monthKeyOf } from "@/lib/budget-month";
import { installationToday } from "@/lib/dates";
import type { BudgetEnvelopeBoard, BudgetEnvelopeItem } from "@/lib/types";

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

import * as useApi from "@/hooks/use-api";

import { BudgetOverview } from "./budget-overview";
import { CardDrawerProvider } from "@/components/ui/card-drawer";

/** The card only ever asks for today's month. */
const MONTH = monthKeyOf(installationToday());

/** The two tied on shortfall. Neither word is a substring of the other or of the card's chrome. */
const TIED = ["Zephyr", "Quartz"];

function row(id: string, name: string, budgeted: number, spent: number): BudgetEnvelopeItem {
  return {
    base_currency: "EUR",
    envelope_id: `env_${id}`,
    month_key: MONTH,
    category_id: id,
    category_name: name,
    category_color: null,
    category_icon: null,
    parent_id: null,
    parent_name: null,
    rollover_enabled: false,
    status: "open",
    opening_balance: 0,
    budgeted_amount: budgeted,
    spent_amount: spent,
    available_amount: budgeted - spent,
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
    own_spent_gross: spent,
    branch_lines: [],
    planned_count: 0,
    planned_unmeasured: false,
    planned_charges: [],
    planned_next_date: null,
    expected_end_of_month: null,
  } as BudgetEnvelopeItem;
}

const ROWS: BudgetEnvelopeItem[] = [
  row("c_zephyr", "Zephyr", 100, 150),
  row("c_quartz", "Quartz", 200, 250),
  // Short too, but by ten — so it is never the worst, and its name stays out of `TIED`.
  row("c_plainrow", "Plainrow", 300, 310),
];

function renderCard(rows: BudgetEnvelopeItem[]) {
  const board = {
    month_key: MONTH,
    items: rows,
    hidden: [],
    total_budgeted: 600,
    total_spent: 710,
    total_available: -110,
    total_overspent: 110,
    total_spent_trace: null,
  } as unknown as BudgetEnvelopeBoard;
  vi.mocked(useApi.useBudgetEnvelopes).mockImplementation(
    (monthKey?: string) =>
      ({
        data: monthKey === MONTH ? board : undefined,
        isLoading: false,
        isFetching: false,
        isError: false,
        refetch: vi.fn(),
        dataUpdatedAt: 0,
      }) as never,
  );
  vi.mocked(useApi.useUpdateCategory).mockReturnValue({ mutate: vi.fn() } as never);
  return render(
    <CardDrawerProvider>
      <BudgetOverview />
    </CardDrawerProvider>,
  );
}

/** The signalled category is the one named EARLIEST: the card's signal sentence sits in its
 *  header, above the row list where both names also appear. */
function signalledFirst(root: HTMLElement): string[] {
  const text = root.textContent ?? "";
  return TIED.map((name) => ({ name, at: text.indexOf(name) }))
    .filter((hit) => hit.at >= 0)
    .sort((a, b) => a.at - b.at)
    .map((hit) => hit.name);
}

describe("the budget card's worst overspend", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("names the same envelope whichever order the board arrives in", () => {
    const forward = renderCard(ROWS);
    const first = signalledFirst(forward.container);
    forward.unmount();

    const backward = renderCard([...ROWS].reverse());
    const second = signalledFirst(backward.container);
    backward.unmount();

    expect(first.length, "both tied categories must be on the card for this to measure a tie").toBe(
      2,
    );
    expect(second[0], "same rows, opposite order in, the same worst overspend named").toBe(
      first[0],
    );
  });
});
