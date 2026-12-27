/**
 * Enter on a control inside a subscription row does what that control says (#2151, item 4).
 *
 * The row's name block is a button of its own (it searches for the item) and handled Enter and
 * Space for every key that reached it, with preventDefault. A control inside it lets its keydown
 * bubble there: Enter on the renewal-date marker ran the row's search and never opened the editor,
 * because the row's preventDefault cancelled the button's own click. The edit action that appears
 * on hover sits in the same block.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { renderWithI18n, screen } from "@/test/render";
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

const streaming: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000002151",
  label: "Streaming BV",
  counterparty_iban: "NL11FLIX0000002151",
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
/** The editor's own field, which stands only while it is open. */
const EDITOR = /billing cycle override/i;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 5, 15, 12, 0, 0));
  localStorage.clear();
  state.recurring = [{ ...streaming }];
});

afterEach(() => {
  vi.useRealTimers();
});

describe("a key pressed on a control inside the row", () => {
  it.each(["{Enter}", " "])(
    "%s on the renewal-date marker opens the editor, not the search",
    async (key) => {
      const search = vi.fn();
      const user = userEvent.setup();
      renderWithI18n(<SubscriptionsCard onDrilldownSearch={search} />);
      expect(screen.queryByText(EDITOR)).toBeNull();

      screen.getByRole("button", { name: MARKER }).focus();
      await user.keyboard(key);

      expect(search).not.toHaveBeenCalled();
      expect(await screen.findByText(EDITOR)).toBeInTheDocument();
    },
  );

  it("Enter on the hover edit action opens the editor, not the search", async () => {
    const search = vi.fn();
    const user = userEvent.setup();
    renderWithI18n(<SubscriptionsCard onDrilldownSearch={search} />);

    screen.getByTitle(/edit subscription metadata/i).focus();
    await user.keyboard("{Enter}");

    expect(search).not.toHaveBeenCalled();
    expect(await screen.findByText(EDITOR)).toBeInTheDocument();
  });

  it("Enter on the link naming the one missing field opens the editor, not the search", async () => {
    state.recurring = [{ ...streaming, notice_period_days: 30 }];
    const search = vi.fn();
    const user = userEvent.setup();
    renderWithI18n(<SubscriptionsCard onDrilldownSearch={search} />);

    screen.getByRole("button", { name: "add end date" }).focus();
    await user.keyboard("{Enter}");

    expect(search).not.toHaveBeenCalled();
    expect(await screen.findByText(EDITOR)).toBeInTheDocument();
  });

  it("Enter on the row's name block itself still searches for the item", async () => {
    const search = vi.fn();
    const user = userEvent.setup();
    renderWithI18n(<SubscriptionsCard onDrilldownSearch={search} />);

    const name = screen.getByText("Streaming BV").closest("[role='button']") as HTMLElement;
    name.focus();
    await user.keyboard("{Enter}");

    expect(search).toHaveBeenCalledWith("Streaming BV");
    expect(screen.queryByText(EDITOR)).toBeNull();
  });
});
