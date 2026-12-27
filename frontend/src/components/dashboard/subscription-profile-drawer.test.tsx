/**
 * The edit panel's notice-window box (#2060).
 *
 * It counts down to the contract end while the notice period is open, and only for an ACTIVE
 * subscription, as the dashboard alert does. It reads what the panel holds now — the status
 * selected and the date entered — so a date cleared in the panel takes the box with it, even
 * while the saved item still carries the server's countdown.
 *
 * The clock is fixed on 15 June 2026 at local noon; every date is built from that day.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { RecurringExpense } from "@/lib/types";

vi.mock("@/hooks/use-api", () => ({
  useUpsertSubscriptionProfile: () => ({ mutateAsync: async () => ({}), isPending: false }),
  useDeleteSubscriptionProfile: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));

import { SubscriptionProfileDrawer } from "./subscription-profile-drawer";

const PINNED = { year: 2026, month: 5, day: 15 };

/** The pinned day plus `days`, as "YYYY-MM-DD" in local time. */
function dayPlus(days: number): string {
  const d = new Date(PINNED.year, PINNED.month, PINNED.day + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Saved with a contract end ten days out and a 30-day notice period: the window is open. */
const saved: RecurringExpense = {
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
  contract_end_date: dayPlus(10),
  notice_period_days: 30,
  subscription_billing_cycle: null,
  subscription_status: "active",
  notice_warning_days: 10,
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(PINNED.year, PINNED.month, PINNED.day, 12, 0, 0));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the subscription panel's notice-window box", () => {
  it("counts down to the contract end for an active subscription", () => {
    renderWithI18n(<SubscriptionProfileDrawer open item={saved} onClose={() => undefined} />);

    expect(screen.getByText("Notice period window is open")).toBeInTheDocument();
    expect(screen.getByText("10 days left until contract end.")).toBeInTheDocument();
  });

  it("is not there while the subscription is pending cancel", () => {
    renderWithI18n(
      <SubscriptionProfileDrawer
        open
        item={{ ...saved, subscription_status: "pending_cancel", notice_warning_days: null }}
        onClose={() => undefined}
      />,
    );

    expect(screen.getByText("Streaming BV")).toBeInTheDocument();
    expect(screen.queryByText("Notice period window is open")).toBeNull();
  });

  it("goes when the date is cleared in the panel, whatever the saved item says", () => {
    renderWithI18n(<SubscriptionProfileDrawer open item={saved} onClose={() => undefined} />);
    expect(screen.getByText("Notice period window is open")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));

    expect(screen.queryByText("Notice period window is open")).toBeNull();
  });
});
