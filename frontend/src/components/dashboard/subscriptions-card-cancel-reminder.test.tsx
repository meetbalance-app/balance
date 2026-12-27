/**
 * The cancel-in-time badge and the marker that asks for its two fields (#2060).
 *
 * The badge counts down to the cancel-by day (contract end minus notice period), and only for an
 * ACTIVE subscription, as the dashboard alert does: pending cancel, paused or canceled has nothing
 * left to cancel in time. The marker stands only while BOTH fields are missing (her B12 of
 * 5 October 2026: on one missing field it was noise on four rows of five).
 *
 * The clock is fixed on 15 June 2026 at local noon; every date is built from that day.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { RecurringExpense } from "@/lib/types";

const state = { recurring: [] as RecurringExpense[] };

vi.mock("@/hooks/queries/dashboard", () => ({
  useRecurringExpenses: () => ({ data: state.recurring, isLoading: false }),
  useSetRecurringOverride: () => ({ mutate: () => undefined }),
  useDeleteRecurringOverride: () => ({ mutate: () => undefined }),
  usePinRecurring: () => ({ mutate: () => undefined }),
  useForecast: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", () => ({
  useUpsertSubscriptionProfile: () => ({ mutateAsync: async () => ({}), isPending: false }),
  useDeleteSubscriptionProfile: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));

import { SubscriptionsCard } from "./subscriptions-card";

const PINNED = { year: 2026, month: 5, day: 15 };

/** The pinned day plus `days`, as "YYYY-MM-DD" in local time. */
function dayPlus(days: number): string {
  const d = new Date(PINNED.year, PINNED.month, PINNED.day + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const streaming: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000002060",
  label: "Streaming BV",
  counterparty_iban: "NL11FLIX0000002060",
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
  subscription_status: "active",
  notice_warning_days: null,
};

const MARKER = /contract end date and a notice period/i;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(PINNED.year, PINNED.month, PINNED.day, 12, 0, 0));
  localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the cancel-by badge on a subscription row", () => {
  it("counts down to the cancel-by day for an active subscription", () => {
    state.recurring = [{ ...streaming, contract_end_date: dayPlus(40), notice_period_days: 10 }];
    renderWithI18n(<SubscriptionsCard />);

    const badge = screen.getByText("30d");
    expect(badge.getAttribute("title")).toMatch(/^Cancel before .+ or it renews$/);
  });

  it("shows no badge while the subscription is pending cancel", () => {
    state.recurring = [
      {
        ...streaming,
        contract_end_date: dayPlus(40),
        notice_period_days: 10,
        subscription_status: "pending_cancel",
      },
    ];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByText("30d")).toBeNull();
    expect(screen.queryByTitle(/^Cancel before/)).toBeNull();
  });
});

describe("the marker that asks for the reminder's two fields", () => {
  it("stands on a row with neither field", () => {
    state.recurring = [{ ...streaming }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByRole("button", { name: MARKER })).toBeInTheDocument();
  });

  it("leaves a row with an end date and no notice period", () => {
    state.recurring = [{ ...streaming, contract_end_date: dayPlus(40), notice_period_days: null }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: MARKER })).toBeNull();
  });

  it("leaves a row with a notice period and no end date", () => {
    state.recurring = [{ ...streaming, contract_end_date: null, notice_period_days: 30 }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: MARKER })).toBeNull();
  });

  it("leaves a row with both fields set", () => {
    state.recurring = [{ ...streaming, contract_end_date: dayPlus(200), notice_period_days: 30 }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: MARKER })).toBeNull();
  });
});

/* ONE MISSING FIELD IS NAMED IN THE ROW (her B12 of 5 October 2026): a link in the second ink on
   the name line, where the marker stands, that opens the same editor. The meta line under it gives
   way to the hover actions, so a link there could not be clicked. */
describe("the row that names the one field it is missing", () => {
  const ADD_NOTICE = /^add notice period$/i;
  const ADD_END = /^add end date$/i;

  it("names the notice period when only the end date is set, and opens the editor", () => {
    state.recurring = [{ ...streaming, contract_end_date: dayPlus(40), notice_period_days: null }];
    renderWithI18n(<SubscriptionsCard />);

    const link = screen.getByRole("button", { name: ADD_NOTICE });
    expect(link.className).toContain("text-text-secondary");
    expect(link.className).toContain("hover:underline");
    expect(screen.queryByRole("button", { name: ADD_END })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(link);
    expect(screen.getByRole("dialog")).toHaveTextContent("Subscription details");
  });

  it("names the end date when only the notice period is set", () => {
    state.recurring = [{ ...streaming, contract_end_date: null, notice_period_days: 30 }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByRole("button", { name: ADD_END })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: ADD_NOTICE })).toBeNull();
  });

  it("names neither when both are missing: the marker alone", () => {
    state.recurring = [{ ...streaming }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByRole("button", { name: MARKER })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: ADD_NOTICE })).toBeNull();
    expect(screen.queryByRole("button", { name: ADD_END })).toBeNull();
  });

  it("names neither when both are set, and draws no marker", () => {
    state.recurring = [{ ...streaming, contract_end_date: dayPlus(200), notice_period_days: 30 }];
    renderWithI18n(<SubscriptionsCard />);

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: MARKER })).toBeNull();
    expect(screen.queryByRole("button", { name: ADD_NOTICE })).toBeNull();
    expect(screen.queryByRole("button", { name: ADD_END })).toBeNull();
  });
});
