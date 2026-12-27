/**
 * A bill the reader stopped is no recurring cost from the day they stopped it (#2904).
 *
 * Since TIME-3 (#2825) the month's charged / still-to-come bar keeps a bill canceled after this
 * month's charge, because that money did leave. The figures of what the set costs from now on
 * kept it too, until the month ended: the year (x12), the month's headline, the open tab's total
 * and the subtitle's count. They drop it at once; the bar keeps its money.
 *
 * The clock is fixed on 15 June 2026; the streaming charge booked on the 10th and was canceled after.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithI18n, screen } from "@/test/render";
import type { MonthForecast, RecurringExpense } from "@/lib/types";
import { formatEur } from "@/lib/utils";
import userEvent from "@testing-library/user-event";

const state = {
  recurring: [] as RecurringExpense[],
  forecast: null as MonthForecast | null,
};

vi.mock("@/hooks/queries/dashboard", () => ({
  useRecurringExpenses: () => ({ data: state.recurring, isLoading: false }),
  useSetRecurringOverride: () => ({ mutate: () => undefined }),
  useDeleteRecurringOverride: () => ({ mutate: () => undefined }),
  usePinRecurring: () => ({ mutate: () => undefined }),
  useForecast: () => ({ data: state.forecast }),
}));

vi.mock("@/hooks/use-api", () => ({
  useUpsertSubscriptionProfile: () => ({ mutateAsync: async () => ({}), isPending: false }),
  useDeleteSubscriptionProfile: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));

import { SubscriptionsCard } from "./subscriptions-card";

/** Booked on the 10th: this month's charge has left the account. */
const streaming: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000001639",
  label: "Streaming BV",
  counterparty_iban: "NL11FLIX0000001639",
  category_id: "cat_entertainment",
  category_name: "Entertainment",
  cadence: "monthly",
  average_amount: 15,
  last_amount: 15,
  monthly_equivalent: 15,
  annual_cost: 180,
  occurrences: 4,
  first_date: "2026-03-10",
  last_date: "2026-06-10",
  next_expected_date: "2026-07-10",
  is_active: true,
  amount_trend: null,
  monthly_equivalent_year_ago: null,
  confidence: 0.9,
  website_url: null,
  tab_override: null,
  is_subscription: true,
  is_fixed_cost: false,
  contract_end_date: null,
  notice_period_days: null,
  subscription_billing_cycle: null,
  subscription_status: null,
  notice_warning_days: null,
};

/** Due on the 12th, and on the 15th the bank has not booked it yet. */
const rent: RecurringExpense = {
  ...streaming,
  key_value: "NL11RENT0000001639",
  label: "Woonstichting Noord",
  counterparty_iban: "NL11RENT0000001639",
  category_id: "cat_housing",
  category_name: "Housing",
  average_amount: 850,
  last_amount: 850,
  monthly_equivalent: 850,
  annual_cost: 10200,
  first_date: "2026-02-12",
  last_date: "2026-05-12",
  next_expected_date: "2026-06-12",
  is_subscription: false,
  is_fixed_cost: true,
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 5, 15, 12, 0, 0));
  localStorage.clear();
  state.recurring = [
    { ...rent, last_date: "2026-06-12", next_expected_date: "2026-07-12" },
    {
      ...streaming,
      subscription_status: "canceled",
      stopped_by_reader: true,
      next_expected_date: null,
    },
  ];
  state.forecast = { upcoming_recurring: [] } as unknown as MonthForecast;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the subscriptions card after the reader stopped a bill charged this month", () => {
  it("states the year and the month without it", () => {
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText(formatEur(-850 * 12, "sum"))).toBeInTheDocument();
    expect(screen.queryByText(formatEur(-865 * 12, "sum"))).toBeNull();
    expect(screen.getByText(`${formatEur(850, "row")} a month`)).toBeInTheDocument();
  });

  it("counts it in no tab's total and not in the subtitle's count", async () => {
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText(/^1 charge · /)).toBeInTheDocument();
    const subscriptionsTab = screen.getByRole("button", { name: /^Subscriptions/ });
    await userEvent.click(subscriptionsTab);
    // The row stays listed, so the reader can open it and set it running again; its tab costs nothing.
    // The list swaps after its exit animation (`AnimatePresence mode="wait"`).
    expect(await screen.findByText("Streaming BV")).toBeInTheDocument();
    expect(subscriptionsTab.parentElement?.lastElementChild?.textContent).toBe(
      formatEur(-0, "row"),
    );
  });

  it("keeps its money in the month's charged part of the bar", () => {
    renderWithI18n(<SubscriptionsCard />);

    const charged = screen.getByText("charged");
    expect(charged.querySelector("b")?.textContent).toBe(formatEur(865, "row"));
  });

  it("opens on the tab whose running bills cost the most, not on a stopped bill's", () => {
    state.recurring = [
      {
        ...rent,
        subscription_status: "canceled",
        stopped_by_reader: true,
        next_expected_date: null,
      },
      { ...streaming, monthly_equivalent: 30 },
    ];
    renderWithI18n(<SubscriptionsCard />);

    const subscriptionsTab = screen.getByRole("button", { name: /^Subscriptions/ });
    expect(subscriptionsTab.getAttribute("aria-pressed")).toBe("true");
    expect(subscriptionsTab.parentElement?.lastElementChild?.textContent).toBe(
      formatEur(-30, "row"),
    );
  });

  it("opens on fixed costs when they are all stopped and there is no subscription", () => {
    state.recurring = [
      {
        ...rent,
        subscription_status: "canceled",
        stopped_by_reader: true,
        next_expected_date: null,
      },
    ];
    renderWithI18n(<SubscriptionsCard />);

    const fixedTab = screen.getByRole("button", { name: /^Fixed costs/ });
    expect(fixedTab.getAttribute("aria-pressed")).toBe("true");
  });

  // #2924: the row says it is stopped, and the tab pills count what keeps coming, as the subtitle does.
  it("marks the stopped row with the status the reader chose", async () => {
    renderWithI18n(<SubscriptionsCard />);

    await userEvent.click(screen.getByRole("button", { name: /^Subscriptions/ }));
    const row = (await screen.findByText("Streaming BV")).closest("li");
    expect(row?.textContent).toContain("Canceled");
  });

  it("marks a paused row as paused and leaves a running row unmarked", async () => {
    state.recurring = [
      { ...rent, last_date: "2026-06-12", next_expected_date: "2026-07-12" },
      {
        ...streaming,
        subscription_status: "paused",
        stopped_by_reader: true,
        next_expected_date: null,
      },
    ];
    renderWithI18n(<SubscriptionsCard />);

    const rentRow = screen.getByText("Woonstichting Noord").closest("li");
    expect(rentRow?.textContent).not.toMatch(/Paused|Canceled/);
    await userEvent.click(screen.getByRole("button", { name: /^Subscriptions/ }));
    const row = (await screen.findByText("Streaming BV")).closest("li");
    expect(row?.textContent).toContain("Paused");
  });

  it("counts no stopped row in the tab pills", () => {
    renderWithI18n(<SubscriptionsCard />);

    const pill = (name: RegExp) =>
      screen.getByRole("button", { name }).lastElementChild?.textContent;
    expect(pill(/^Subscriptions/)).toBe("0");
    expect(pill(/^Fixed costs/)).toBe("1");
  });
});
