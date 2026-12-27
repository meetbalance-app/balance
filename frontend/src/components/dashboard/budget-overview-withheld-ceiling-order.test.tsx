/**
 * The budget card's list puts a withheld ceiling last, never among the zeros (#2117, item 5).
 *
 * The list is sorted on each row's ceiling, largest first. A ceiling the server withheld (its
 * opening could not be converted) arrives as null, and the sort read it as 0: it landed among the
 * real zeros, in the order the board happened to send them, posing as a ceiling of nothing. A
 * withheld figure is unknown, not small, so it sorts after every number.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import { monthKeyOf } from "@/lib/budget-month";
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
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  useCategories: vi.fn(() => ({ data: [], isLoading: false })),
  usePlanSuggestions: vi.fn(() => ({ data: undefined })),
  useUpdateCategory: vi.fn(),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
}));

import * as useApi from "@/hooks/use-api";

import { BudgetOverview } from "./budget-overview";
import { CardDrawerProvider } from "@/components/ui/card-drawer";

const MONTH = monthKeyOf(new Date());

/** A row that spent nothing: its ceiling is `opening + budgeted`, null when the opening is. */
function row(
  id: string,
  name: string,
  budgeted: number,
  opening: number | null,
): BudgetEnvelopeItem {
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
    opening_balance: opening,
    budgeted_amount: budgeted,
    spent_amount: 0,
    available_amount: opening === null ? null : opening + budgeted,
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
    own_spent_gross: 0,
    branch_lines: [],
    planned_count: 0,
    planned_unmeasured: false,
    planned_charges: [],
    planned_next_date: null,
    expected_end_of_month: null,
  } as unknown as BudgetEnvelopeItem;
}

/** A child of the group `Dunmore`: the card shows the group's row, its ceiling the children's sum. */
function child(id: string, budgeted: number, opening: number | null): BudgetEnvelopeItem {
  return { ...row(id, id, budgeted, opening), parent_id: "c_dunmore", parent_name: "Dunmore" };
}

/** Each name once on the card, and none inside another or inside the card's own words. */
const NAMES = ["Alderbrook", "Birchwood", "Cedarvale", "Dunmore"];

function renderedOrder(rows: BudgetEnvelopeItem[]): string[] {
  const board = {
    month_key: MONTH,
    items: rows,
    hidden: [],
    total_budgeted: null,
    total_spent: 0,
    total_available: null,
    total_overspent: 0,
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
  const { container, unmount } = render(
    <CardDrawerProvider>
      <BudgetOverview />
    </CardDrawerProvider>,
  );
  const text = container.textContent ?? "";
  unmount();
  return NAMES.map((name) => ({ name, at: text.indexOf(name) }))
    .filter((hit) => hit.at >= 0)
    .sort((a, b) => a.at - b.at)
    .map((hit) => hit.name);
}

describe("the budget card's list order", () => {
  it("puts a withheld ceiling after a zero one, whatever order the board sends", () => {
    // Withheld first, as a board may send it: the old sort kept it ahead of the real zero.
    const rows = [
      row("c_birch", "Birchwood", 50, null),
      row("c_cedar", "Cedarvale", 0, 0),
      row("c_alder", "Alderbrook", 100, 0),
    ];
    expect(renderedOrder(rows)).toEqual(["Alderbrook", "Cedarvale", "Birchwood"]);
    expect(renderedOrder([...rows].reverse())).toEqual(["Alderbrook", "Cedarvale", "Birchwood"]);
  });

  it("puts a group whose ceiling is withheld after a ceiling taken below zero", () => {
    // One child's opening withheld withholds the group's sum; the old sort read it as 0, above -20.
    const rows = [
      row("c_alder", "Alderbrook", 100, 0),
      row("c_cedar", "Cedarvale", -20, 0),
      child("c_dun_a", 30, null),
      child("c_dun_b", 40, 0),
    ];
    expect(renderedOrder(rows)).toEqual(["Alderbrook", "Cedarvale", "Dunmore"]);
  });
});
