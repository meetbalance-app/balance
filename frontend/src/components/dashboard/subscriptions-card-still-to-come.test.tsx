/**
 * A bill past its day and not yet booked is still to come on the subscriptions card (#1639).
 *
 * The forecast keeps such a bill in `upcoming_recurring` until the bank books it (#1608), and the
 * card's charged / still-to-come bar summed that list from today on only. A rent due on the 12th
 * and still unbooked on the 15th dropped out of "still to come" and counted as charged, the part
 * of the month that has already left, while its money was still in the account.
 *
 * The clock is fixed on 15 June 2026, three days after the rent's day.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithI18n, screen } from "@/test/render";
import type { MonthForecast, RecurringExpense } from "@/lib/types";
import { formatEur } from "@/lib/utils";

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
  state.recurring = [rent, streaming];
  // What the forecast sends on the 15th: the rent stays in its list until the bank books it.
  state.forecast = {
    upcoming_recurring: [
      {
        label: "Woonstichting Noord",
        amount: 850,
        expected_date: "2026-06-12",
        category_id: "cat_housing",
      },
    ],
  } as unknown as MonthForecast;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the subscriptions card's charged / still-to-come bar", () => {
  it("counts a bill past its day and not yet booked as still to come", () => {
    renderWithI18n(<SubscriptionsCard />);

    const stillToCome = screen.getByText("still to come");
    expect(stillToCome.querySelector("b")?.textContent).toBe(formatEur(850, "row"));
    // Only the streaming charge, booked on the 10th, has left the account this month.
    const charged = screen.getByText("charged");
    expect(charged.querySelector("b")?.textContent).toBe(formatEur(15, "row"));
    // The drawer that says WHICH lists it too, so its total is the bar's figure.
    const trigger = screen.getByRole("button", { name: /What is still coming this month/ });
    expect(trigger.textContent).toContain("1");
  });

  it("leaves a bill the reader stopped out of charged, as still to come leaves it out (#2825, TIME-3)", () => {
    /* The rent canceled and not booked since: the forecast no longer lists it, so a month total
       that kept it put 850 in "charged", money that never left the account. */
    state.recurring = [
      {
        ...rent,
        subscription_status: "canceled",
        stopped_by_reader: true,
        next_expected_date: null,
      },
      streaming,
    ];
    state.forecast = { upcoming_recurring: [] } as unknown as MonthForecast;
    renderWithI18n(<SubscriptionsCard />);

    const charged = screen.getByText("charged");
    expect(charged.querySelector("b")?.textContent).toBe(formatEur(15, "row"));
  });

  it("keeps a bill charged this month and stopped after it in charged: that money left", () => {
    state.recurring = [
      rent,
      {
        ...streaming,
        subscription_status: "canceled",
        stopped_by_reader: true,
        next_expected_date: null,
      },
    ];
    renderWithI18n(<SubscriptionsCard />);

    // The streaming charge booked on 10 June, canceled after: its 15 left the account this month.
    const charged = screen.getByText("charged");
    expect(charged.querySelector("b")?.textContent).toBe(formatEur(15, "row"));
  });
});
