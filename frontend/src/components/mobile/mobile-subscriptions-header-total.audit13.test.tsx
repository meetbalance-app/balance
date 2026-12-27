/**
 * audit13 MOB: the phone heads its card "Subscriptions & fixed costs" and prints, beside that title,
 * the total of the ONE tab that was open (mobile-dashboard-cards.tsx, `SubscriptionsCard`). The desktop's
 * Recurring card states the month's cost of every active recurring payment (subscriptions-card.tsx:702,
 * `monthlyTotal = sumOrNull(activeItems...)`, "answerMonthly").
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";

const BASE = [
  {
    label: "Netflix",
    key_value: "netflix",
    is_subscription: true,
    is_fixed_cost: false,
    monthly_equivalent: 15.99,
  },
  {
    label: "Rent",
    key_value: "rent",
    is_subscription: false,
    is_fixed_cost: true,
    monthly_equivalent: 1200,
  },
].map((r) => ({
  ...r,
  key_kind: "counterparty",
  is_active: true,
  tab_override: null,
  category_id: null,
  category_name: null,
  notice_warning_days: null,
  amount_trend: null,
}));
const state: {
  rows: (Omit<(typeof BASE)[number], "monthly_equivalent"> & {
    monthly_equivalent: number | null;
  })[];
} = {
  rows: BASE,
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRecurringExpenses: () => ({ data: state.rows, isLoading: false, isError: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { SubscriptionsCard } from "./mobile-dashboard-cards";

beforeEach(() => {
  state.rows = BASE;
});

const headOf = () =>
  screen.getByText(en.mobile.subsTitle).parentElement!.parentElement!.textContent ?? "";
const perMonth = (amount: number | null) => `${formatEur(amount, "row")}${en.mobile.perMonthShort}`;

describe("audit13 MOB: the phone's 'Subscriptions & fixed costs' figure", () => {
  it("is the month's cost of the subscriptions AND the fixed costs, as its title says", () => {
    render(<SubscriptionsCard />);
    const title = screen.getByText(en.mobile.subsTitle);
    const head = title.parentElement!.parentElement!.textContent ?? "";
    const both = `${formatEur(1215.99, "row")}${en.mobile.perMonthShort}`;
    expect(
      head,
      `the phone's card head reads "${head}": the title says subscriptions & fixed costs, the figure is the ` +
        `Subscriptions tab alone; the desktop's Recurring card says ${formatEur(1215.99, "row")} a month for these two payments`,
    ).toContain(both);
  });

  it("stays the same figure on the Fixed costs tab", async () => {
    render(<SubscriptionsCard />);
    await userEvent.click(screen.getByRole("button", { name: en.mobile.subsTabFixed }));
    expect(headOf()).toContain(perMonth(1215.99));
  });

  it("leaves an ended payment out, and is withheld when one active payment has no price", () => {
    state.rows = [
      ...BASE,
      { ...BASE[0]!, label: "Old gym", key_value: "gym", is_active: false, monthly_equivalent: 40 },
    ];
    const first = render(<SubscriptionsCard />);
    expect(headOf()).toContain(perMonth(1215.99));
    first.unmount();
    state.rows = [
      ...BASE,
      { ...BASE[1]!, label: "Loan", key_value: "loan", monthly_equivalent: null },
    ];
    render(<SubscriptionsCard />);
    expect(headOf()).toContain(perMonth(null));
  });

  it("leaves a bill the reader stopped out of the head, the tabs and the rows at once (#2904)", async () => {
    state.rows = [
      ...BASE,
      {
        ...BASE[0]!,
        label: "Old streaming",
        key_value: "old",
        monthly_equivalent: 9.99,
        stopped_by_reader: true,
      },
      {
        ...BASE[1]!,
        label: "Old storage",
        key_value: "storage",
        monthly_equivalent: 50,
        stopped_by_reader: true,
      },
    ] as typeof state.rows;
    render(<SubscriptionsCard />);
    expect(headOf()).toContain(perMonth(1215.99));
    expect(screen.queryByText("Old streaming")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: en.mobile.subsTabFixed }));
    expect(screen.queryByText("Old storage")).toBeNull();
    expect(screen.getByText("Rent")).toBeInTheDocument();
  });

  it("tells a reader who stopped every bill that the tab is empty, not that nothing was found", () => {
    state.rows = BASE.map((r) => ({ ...r, stopped_by_reader: true })) as typeof state.rows;
    render(<SubscriptionsCard />);
    expect(screen.queryByText(en.mobile.emptySubscriptions)).toBeNull();
    expect(screen.getByText(en.mobile.subsEmpty)).toBeInTheDocument();
  });
});
