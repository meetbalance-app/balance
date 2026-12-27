/**
 * The phone ranks on one money field and then cuts (#514) — three cards, three caps.
 *
 * `sort` is stable, so two categories at the same total keep the order they ARRIVED in, and that
 * order came from a `GROUP BY` with no `ORDER BY`. #928 gave every backend consumer a stated
 * order; this file pins the other half of the acceptance — that the screens do not depend on it at
 * all. Same rows in, opposite order in, identical names out.
 *
 * EVERY CASE ALSO COUNTS WHAT IT FOUND. The assertion is forward-against-reversed, and two renders
 * that drew nothing agree perfectly — which is how the first draft of the sister file for Reports
 * passed while measuring nothing at all.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = {
  breakdown: [] as unknown[],
  // The budgets block reads the envelope board, not the breakdown (#1255).
  board: undefined as unknown,
  summary: { total_income_month: 5000, total_expenses_month: 3000 } as unknown,
};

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
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    // The whole answer (#1685): the slices and the totals they come to, nothing uncategorised.
    useCategoryBreakdownFull: () => {
      const spend = (state.breakdown as { total: number }[]).reduce((s, c) => s + c.total, 0);
      return {
        data: {
          items: state.breakdown,
          grand_total: spend,
          uncategorized_total: 0,
          total_spend: spend,
        },
        isLoading: false,
        isError: false,
      };
    },
    useBudgetEnvelopes: () => ({ data: state.board, isLoading: false, isError: false }),
    useDashboardSummary: () => ({ data: state.summary, isLoading: false, isError: false }),
    // The hero renders an empty state with no accounts, and then no card below it is reached.
    useAccounts: () => ({
      data: [{ id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" }],
      isLoading: false,
      isError: false,
    }),
    // A resolver, not a query result — the blanket stub would hand the screens an object.
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { MoneyFlowCard } from "./mobile-dashboard-cards";
import { MobileDashboard } from "./screens/mobile-dashboard";
import { MobileReports } from "./screens/mobile-reports";

/** Distinctive, non-overlapping words: none is a substring of another, and none occurs in the
 *  surrounding chrome — so finding one in the rendered text means the row was drawn. */
const WORDS = [
  "Zephyr",
  "Quartz",
  "Nimbus",
  "Basalt",
  "Cobalt",
  "Dahlia",
  "Ember",
  "Fjord",
  "Gypsum",
  "Harrow",
];

function orderOfNames(root: HTMLElement, names: string[]): string[] {
  const text = root.textContent ?? "";
  return names
    .map((name) => ({ name, at: text.indexOf(name) }))
    .filter((hit) => hit.at >= 0)
    .sort((a, b) => a.at - b.at)
    .map((hit) => hit.name);
}

/** Two clear winners and eight tied at one value, so every cap below (six, three, six) lands
 *  inside the tie and nothing but the input's order decides who makes it. */
function rows(budgeted: boolean) {
  return WORDS.map((word, i) => ({
    category_id: `c_${String(i).padStart(2, "0")}`,
    category_name: word,
    parent_id: null,
    color: null,
    total: i < 2 ? 900 - i : 100,
    budget: budgeted ? 500 : 0,
    budget_used_pct: 20,
  }));
}

/** The same ten as BOARD ROWS: two clear winners on Spent and eight tied, every one with a
 *  ceiling of 500, so the phone's cap of three lands inside the tie. */
function envelopes() {
  return WORDS.map((word, i) => {
    const spent = i < 2 ? 900 - i : 100;
    return {
      envelope_id: `env_${i}`,
      month_key: "2026-01",
      category_id: `c_${String(i).padStart(2, "0")}`,
      category_name: word,
      category_color: null,
      category_icon: null,
      parent_id: null,
      parent_name: null,
      opening_balance: 0,
      budgeted_amount: 500,
      spent_amount: spent,
      available_amount: 500 - spent,
      refunded_amount: 0,
      own_spent_gross: spent,
      branch_lines: [],
    };
  });
}

const PERIOD = { from_date: "2026-01-01", to_date: "2026-01-31", label: "January 2026" };

/** Render the same tree twice, forward and reversed, and hand back both name orders. */
function bothWays(
  fixture: unknown[],
  draw: () => { container: HTMLElement; unmount: () => void },
  after?: (container: HTMLElement) => void,
  place: (rows: unknown[]) => void = (rows) => {
    state.breakdown = rows;
  },
): [string[], string[]] {
  place(fixture);
  const forward = draw();
  after?.(forward.container);
  const first = orderOfNames(forward.container, WORDS);
  forward.unmount();

  place([...fixture].reverse());
  const backward = draw();
  after?.(backward.container);
  const second = orderOfNames(backward.container, WORDS);
  backward.unmount();

  return [first, second];
}

beforeEach(() => {
  state.breakdown = [];
  state.board = undefined;
  state.summary = { total_income_month: 5000, total_expenses_month: 3000 };
});

describe("the phone's money-flow card", () => {
  it("names the same six categories whichever order the breakdown arrives in", () => {
    const [first, second] = bothWays(rows(false), () =>
      render(<MoneyFlowCard period={PERIOD as never} />),
    );
    expect(first.length, "the card draws six categories").toBe(6);
    expect(second, "same rows, opposite order in, identical names out").toEqual(first);
  });
});

describe("the phone's dashboard budgets", () => {
  it("names the same three envelopes whichever order the board arrives in", () => {
    /* THE MONEY-FLOW CARD IS ON THIS SCREEN TOO, above the budgets, and it draws six category
       names of its own from the breakdown — so a screen-wide reading measured that card's cap and
       not this one's. Its own empty state is the way out: with nothing earned and nothing spent it
       draws no categories, and the three names left on the screen are the budgets block's, which
       reads the envelope board (#1255). */
    state.summary = { total_income_month: 0, total_expenses_month: 0 };
    const [first, second] = bothWays(
      envelopes(),
      () => render(<MobileDashboard />),
      undefined,
      (items) => {
        state.board = { items, total_spent: 0, total_available: 0 };
      },
    );
    expect(first.length, "the budgets block draws three rows").toBe(3);
    expect(second, "same rows, opposite order in, identical names out").toEqual(first);
  });
});

describe("the phone's Reports categories tab", () => {
  it("lists and draws the same categories whichever order the breakdown arrives in", () => {
    const [first, second] = bothWays(
      rows(false),
      () => render(<MobileReports />),
      (container) => {
        /* The tab strip is four icon buttons carrying only an `aria-label`; categories is the
           second. Clicking the wrong one draws no category names at all, and the length assertion
           below is what says so — this does not fail silently. */
        const tabs = container.querySelectorAll("button[aria-label]");
        expect(tabs.length, "the reports tab strip renders four tabs").toBeGreaterThanOrEqual(4);
        fireEvent.click(tabs[1]!);
      },
    );
    expect(first.length, "the categories tab draws every category that spent").toBeGreaterThan(1);
    expect(second, "same rows, opposite order in, identical names out").toEqual(first);
  });
});
