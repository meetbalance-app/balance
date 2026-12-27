/**
 * One fact per sentence on the Recurring card (#1818, the owner's decision of 1 October 2026).
 *
 * The reading line ran four things together: "Voorbeeldverzekeraar is 40% more expensive than last
 * year · June 2026 · fixed for the year · €480 more than last year … from €600 to €640 a month".
 * The first is one item, the last is the total of every item known for a year, and a shorter
 * sentence would have hung the totals on that one item, where they are not true. Now the item's
 * sentence carries the item's own two amounts, the total stands on its own line under the amount,
 * the month stays the first clause after the reason (her R18), and only "fixed for the year" is
 * detail, gone at rest.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { renderWithI18n, screen } from "@/test/render";
import type { RecurringExpense } from "@/lib/types";
import { formatEur, formatMonthLabel } from "@/lib/utils";

const state = { recurring: [] as RecurringExpense[], rest: false };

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

vi.mock("@/hooks/use-rest-mode", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-rest-mode")>();
  return { ...actual, useRestMode: () => ({ rest: state.rest, setRest: () => undefined }) };
});

const { SubscriptionsCard } = await import("./subscriptions-card");

const base: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11INSU0000001818",
  label: "Voorbeeldverzekeraar",
  counterparty_iban: "NL11INSU0000001818",
  category_id: "cat_insurance",
  category_name: "Insurance",
  cadence: "monthly",
  average_amount: 140,
  last_amount: 140,
  monthly_equivalent: 140,
  annual_cost: 1680,
  occurrences: 14,
  first_date: "2025-05-10",
  last_date: "2026-06-10",
  next_expected_date: "2026-07-10",
  is_active: true,
  amount_trend: 40,
  monthly_equivalent_year_ago: 100,
  confidence: 0.9,
  website_url: null,
  tab_override: null,
  is_subscription: false,
  is_fixed_cost: true,
  contract_end_date: null,
  notice_period_days: null,
  subscription_billing_cycle: null,
  subscription_status: null,
  notice_warning_days: null,
};

/** The insurer rose from € 100 to € 140 a month; rent and energy stood still. Together, known
 *  for a year: € 600 a month then, € 640 now, € 480 more over a year. */
const ledger = (): RecurringExpense[] => [
  base,
  {
    ...base,
    key_value: "NL11RENT0000001818",
    label: "Woonstichting Noord",
    counterparty_iban: "NL11RENT0000001818",
    average_amount: 300,
    last_amount: 300,
    monthly_equivalent: 300,
    annual_cost: 3600,
    amount_trend: 0,
    monthly_equivalent_year_ago: 300,
  },
  {
    ...base,
    key_value: "NL11ENER0000001818",
    label: "Energie Oost",
    counterparty_iban: "NL11ENER0000001818",
    average_amount: 200,
    last_amount: 200,
    monthly_equivalent: 200,
    annual_cost: 2400,
    amount_trend: 0,
    monthly_equivalent_year_ago: 200,
  },
];

/** The card's own month, read the way it reads it: the local calendar's. */
const thisMonth = () => {
  const now = new Date();
  return formatMonthLabel(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
};

const readingLine = (container: HTMLElement) =>
  container.querySelector("[data-reading-line]")?.textContent ?? "";

afterEach(() => {
  cleanup();
  state.rest = false;
});

describe("the Recurring card says one fact per sentence (#1818)", () => {
  it("gives the item's sentence its own two amounts and never the totals", () => {
    state.recurring = ledger();
    const { container } = renderWithI18n(<SubscriptionsCard />);

    const line = readingLine(container);
    const own = `Voorbeeldverzekeraar: 40% more expensive than last year, ${formatEur(140, "row")} a month instead of ${formatEur(100, "row")}`;
    expect(line.slice(0, own.length)).toBe(own);
    // The month is the first clause behind the reason, and the total is nowhere in this line.
    expect(line).toContain(`${own} · ${thisMonth()}`);
    for (const total of [formatEur(600, "sum"), formatEur(640, "sum"), formatEur(480, "sum")]) {
      expect(line).not.toContain(total);
    }
    // The total stands on a line of its own.
    expect(
      screen.getByText(
        `${formatEur(480, "sum")} more than last year, because your costs went from ${formatEur(600, "sum")} to ${formatEur(640, "sum")} a month`,
      ),
    ).toBeInTheDocument();
  });

  it("keeps the month at rest and lets only 'fixed for the year' go", () => {
    state.recurring = ledger();
    const full = readingLine(renderWithI18n(<SubscriptionsCard />).container);
    expect(full).toContain("fixed for the year");
    cleanup();

    state.rest = true;
    const resting = readingLine(renderWithI18n(<SubscriptionsCard />).container);
    expect(resting).toContain(thisMonth());
    expect(resting).not.toContain("fixed for the year");
  });

  it("lights only for a rise it can name with the item's own year", () => {
    // A level that moved between its first charges and its last, with no charge a year back:
    // there is no "last year" to name, so no sentence and no signal.
    state.recurring = ledger().map((r) =>
      r.label === "Voorbeeldverzekeraar" ? { ...r, monthly_equivalent_year_ago: null } : r,
    );
    const { container } = renderWithI18n(<SubscriptionsCard />);

    expect(readingLine(container)).not.toContain("more expensive than last year");
    expect(screen.queryByRole("button", { name: "Look at Voorbeeldverzekeraar" })).toBeNull();
  });
});
