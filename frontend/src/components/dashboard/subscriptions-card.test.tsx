import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";
import type { RecurringExpense } from "@/lib/types";

const upsertSpy = vi.fn();
const deleteSpy = vi.fn();

vi.mock("@/hooks/queries/dashboard", () => ({
  useRecurringExpenses: vi.fn(),
  useSetRecurringOverride: vi.fn(),
  useDeleteRecurringOverride: vi.fn(),
  usePinRecurring: vi.fn(),
  // The card reads the forecast for its charged/still-to-come bar; the bucketing tests below
  // do not depend on it, so an empty forecast is the honest stand-in.
  useForecast: vi.fn(() => ({ data: undefined })),
}));

vi.mock("@/hooks/use-api", () => ({
  useUpsertSubscriptionProfile: vi.fn(),
  useDeleteSubscriptionProfile: vi.fn(),
}));

import { SubscriptionsCard } from "./subscriptions-card";

import {
  useRecurringExpenses,
  useSetRecurringOverride,
  useDeleteRecurringOverride,
  usePinRecurring,
} from "@/hooks/queries/dashboard";
import { useUpsertSubscriptionProfile, useDeleteSubscriptionProfile } from "@/hooks/use-api";

const recurringItem: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000000001",
  label: "Netflix.com",
  counterparty_iban: "NL11FLIX0000000001",
  category_id: "cat_entertainment",
  category_name: "Entertainment",
  cadence: "monthly",
  average_amount: 12.99,
  last_amount: 12.99,
  monthly_equivalent: 12.99,
  annual_cost: 155.88,
  occurrences: 4,
  first_date: "2026-02-10",
  last_date: "2026-05-10",
  next_expected_date: "2026-06-10",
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

describe("SubscriptionsCard subscription profile drawer", () => {
  beforeEach(() => {
    localStorage.clear();
    upsertSpy.mockReset();
    deleteSpy.mockReset();
    upsertSpy.mockResolvedValue({});
    deleteSpy.mockResolvedValue(undefined);

    vi.mocked(useRecurringExpenses).mockReturnValue({
      data: [recurringItem],
      isLoading: false,
    } as ReturnType<typeof useRecurringExpenses>);

    vi.mocked(useSetRecurringOverride).mockReturnValue({
      mutate: vi.fn(),
    } as unknown as ReturnType<typeof useSetRecurringOverride>);

    vi.mocked(useDeleteRecurringOverride).mockReturnValue({
      mutate: vi.fn(),
    } as unknown as ReturnType<typeof useDeleteRecurringOverride>);

    vi.mocked(usePinRecurring).mockReturnValue({
      mutate: vi.fn(),
    } as unknown as ReturnType<typeof usePinRecurring>);

    vi.mocked(useUpsertSubscriptionProfile).mockReturnValue({
      mutateAsync: upsertSpy,
      isPending: false,
    } as unknown as ReturnType<typeof useUpsertSubscriptionProfile>);

    vi.mocked(useDeleteSubscriptionProfile).mockReturnValue({
      mutateAsync: deleteSpy,
      isPending: false,
    } as unknown as ReturnType<typeof useDeleteSubscriptionProfile>);
  });

  it("opens drawer and saves metadata", async () => {
    renderWithI18n(<SubscriptionsCard />);

    fireEvent.click(screen.getByTitle("Edit subscription metadata"));
    expect(await screen.findByText("Subscription details")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("e.g. 30"), {
      target: { value: "45" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));

    await waitFor(() => {
      expect(upsertSpy).toHaveBeenCalledTimes(1);
    });
    // No start date and no unchanged cycle: the server keeps what the body leaves out (#2167).
    expect(upsertSpy).toHaveBeenCalledWith({
      keyKind: "iban",
      keyValue: "NL11FLIX0000000001",
      body: {
        contract_end_date: null,
        notice_period_days: 45,
        status: "active",
      },
    });
  });

  it("marks a subscription with no contract end or notice period on its row, and opens the editor", async () => {
    /* Her round-7 ruling: the card-level nudge is gone. The riser note in that zone is an
       INSIGHT — it says something the reader did not know — and a nudge is a TASK. Sharing one
       place, the insight loses. "Set a renewal date" is record-keeping rather than a statement
       about your money, so it belongs on the row of the item that is missing it, silently. */
    renderWithI18n(<SubscriptionsCard />);

    const marker = await screen.findByRole("button", {
      name: /contract end date and a notice period|einddatum van het contract en de opzegtermijn/i,
    });
    // Silent: a marker, not a sentence — no button label, no copy in the card body.
    expect(marker.textContent).toBe("");

    fireEvent.click(marker);
    expect(await screen.findByText("Subscription details")).toBeInTheDocument();
  });

  it("buckets by the backend is_fixed_cost flag, not hardcoded category hints", () => {
    // category_id "cat_entertainment" would have been forced into Subscriptions by
    // the old hardcoded SUBSCRIPTION_CATS set; the backend now classifies it as a
    // fixed cost, and that flag must win.
    const fixedItem: RecurringExpense = {
      ...recurringItem,
      key_value: "NL44INSU0000000001",
      label: "VGZ",
      category_id: "cat_entertainment",
      is_subscription: false,
      is_fixed_cost: true,
    };
    vi.mocked(useRecurringExpenses).mockReturnValue({
      data: [fixedItem],
      isLoading: false,
    } as ReturnType<typeof useRecurringExpenses>);

    renderWithI18n(<SubscriptionsCard />);

    /* ANCHORED, AND TOLERANT OF THE ONE SPACE JSDOM CANNOT KNOW ABOUT. The pill renders
       `{tab.label}<span>{tab.count}</span>` with no text node between them; the gap you see is
       `gap-1.5` on an `inline-flex` button. In a browser the span is a flex item, so it is
       blockified and the accessible name comes out "Subscriptions 0". jsdom loads no CSS, so
       from jsdom 30 the span stays inline and the name is "Subscriptions0" — the same DOM, a
       different stylesheet. The count and the label are what this test is about (the buckets come
       from the backend's is_fixed_cost flag, not from category hints), so both are still pinned,
       and `^...$` keeps a wrong count from passing. */
    expect(screen.getByRole("button", { name: /^Subscriptions\s*0$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Fixed costs\s*1$/ })).toBeInTheDocument();
  });
});
