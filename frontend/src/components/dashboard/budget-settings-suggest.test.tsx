/**
 * Suggest in the Set budgets dialog fills in the envelope board's suggestion (#1977).
 *
 * It proposed a figure of its own: a top-level category's own outflows on synced accounts over
 * the closed months, divided by their number. The envelope counts net, with every subcategory,
 * so Home with Rent under it — 400 a month on Rent, 20 on Home itself — was offered 20 where the
 * board's suggestion for the branch is 420. The server serves that suggestion for every top-level
 * category, a budgeted one or not (`GET /budgets/plan-suggestions`); the dialog only reads it.
 *
 * The category breakdown below answers what the old dialog read for that ledger over three whole
 * months (60 on Home, 1200 on Rent), so a dialog still dividing it proposes 20 and fails here.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";

/** Stable references: the dialog derives its rows and its drafts from these on every render. */
const fixtures = vi.hoisted(() => {
  const category = (
    id: string,
    name: string,
    parent_id: string | null,
    monthly_budget: number,
  ) => ({
    id,
    name,
    color: null,
    icon: null,
    monthly_budget,
    is_system: false,
    parent_id,
    kind: "expense",
  });
  return {
    category,
    categories: [] as ReturnType<typeof category>[],
    suggestions: [] as { category_id: string; suggested_allocation: number }[],
  };
});

/** What the dialog asks the server for, and whether it asks at all. */
const planSuggestions = vi.hoisted(() =>
  vi.fn((enabled?: boolean) => ({
    data: enabled
      ? { base_currency: "EUR", month_key: "2026-09", items: fixtures.suggestions }
      : undefined,
  })),
);

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, isError: false });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: fixtures.categories, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    usePlanSuggestions: planSuggestions,
    // What the dialog read before #1977: each category's own outflows over three whole months.
    useCategoryBreakdown: (_filter: unknown, enabled?: boolean) => ({
      data: enabled
        ? [
            { category_id: "cat_home", total: 60 },
            { category_id: "cat_rent", total: 1200 },
          ]
        : undefined,
    }),
    useFirstWholeMonth: () => ({ data: { cashflow: "2025-01-01", spend: "2025-01-01" } }),
  };
});

import { BudgetSettings } from "./budget-settings";

function suggest(): HTMLElement {
  return screen.getByRole("button", { name: en.budgetSettings.suggest });
}

function field(name: string): HTMLElement {
  return screen.getByRole("textbox", { name });
}

/** Home with Rent under it; `budget` is Home's monthly budget, 0 for none. */
function openHome(
  budget: number,
  suggestions = [{ category_id: "cat_home", suggested_allocation: 420 }],
) {
  fixtures.categories = [
    fixtures.category("cat_home", "Home", null, budget),
    fixtures.category("cat_rent", "Rent", "cat_home", 0),
  ];
  fixtures.suggestions = suggestions;
  render(<BudgetSettings open onClose={vi.fn()} />);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-15T12:00:00"));
  planSuggestions.mockClear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("Suggest reads the board's suggestion (#1977)", () => {
  it("proposes 420 for a parent spending 20 itself and 400 through its subcategory", () => {
    openHome(300);
    fireEvent.click(suggest());
    expect(field("Home")).toHaveValue("420");
    expect(suggest()).toHaveAttribute("title", en.budgetSettings.suggestHint);
  });

  it("proposes it for a category that has no budget yet", () => {
    openHome(0);
    fireEvent.click(suggest());
    expect(field("Home")).toHaveValue("420");
  });

  it("drops the board's figure into the field from the row as well", () => {
    openHome(0);
    fireEvent.click(screen.getByRole("button", { name: /420/ }));
    expect(field("Home")).toHaveValue("420");
  });

  it("keeps the cents the board's figure has", () => {
    openHome(0, [{ category_id: "cat_home", suggested_allocation: 412.5 }]);
    fireEvent.click(suggest());
    expect(field("Home")).toHaveValue("412.5");
  });

  it("is off, and says why, when the board has nothing to suggest", () => {
    openHome(0, []);
    expect(suggest()).toBeDisabled();
    expect(suggest()).toHaveAttribute("title", en.budgetSettings.suggestHintNone);
  });
});

describe("the closed dialog (#1526)", () => {
  it("asks nothing while it is closed", () => {
    fixtures.categories = [fixtures.category("cat_home", "Home", null, 0)];
    render(<BudgetSettings open={false} onClose={vi.fn()} />);
    expect(planSuggestions).toHaveBeenCalled();
    expect(planSuggestions.mock.calls.every((call) => call[0] === false)).toBe(true);
  });
});

/* THE FIELD'S SIGN IS THE BASE'S (#1850): a budget is set in the installation's currency. */
describe("the budget field on a dollar installation", () => {
  afterEach(() => setInstallationRegion({ ...DEFAULT_REGION }));

  it("carries the dollar, not the euro", () => {
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
    openHome(0);
    expect(field("Home").parentElement?.textContent).toContain("$");
    expect(field("Home").parentElement?.textContent).not.toContain("€");
  });
});
