/**
 * #1338 — the phone files a recurring payment on the tab the desktop card does.
 *
 * The phone read the two detector flags alone: a payment the reader had moved to Subscriptions
 * stayed a fixed cost here, and one with neither flag was on neither tab. It reads the desktop
 * card's rule now (`recurringTab`): the reader's choice, then the flags, and neither is fixed.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

const ROWS = [
  {
    label: "Netflix",
    key_value: "netflix",
    is_subscription: true,
    is_fixed_cost: false,
    tab_override: null,
  },
  // Fixed by the detector, moved to Subscriptions by the reader.
  {
    label: "Odido",
    key_value: "odido",
    is_subscription: false,
    is_fixed_cost: true,
    tab_override: "subscriptions",
  },
  // Neither flag.
  {
    label: "Gym",
    key_value: "gym",
    is_subscription: false,
    is_fixed_cost: false,
    tab_override: null,
  },
].map((r) => ({
  ...r,
  key_kind: "counterparty",
  is_active: true,
  monthly_equivalent: -20,
  category_id: null,
  category_name: null,
  notice_warning_days: null,
  amount_trend: null,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRecurringExpenses: () => ({ data: ROWS, isLoading: false, isError: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { SubscriptionsCard } from "./mobile-dashboard-cards";

describe("the phone's subscriptions card", () => {
  it("lists the moved payment under Subscriptions and the unflagged one under Fixed costs", () => {
    render(<SubscriptionsCard />);
    expect(screen.getByText("Netflix")).toBeTruthy();
    expect(screen.getByText("Odido")).toBeTruthy();
    expect(screen.queryByText("Gym")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Fixed costs" }));
    expect(screen.getByText("Gym")).toBeTruthy();
    expect(screen.queryByText("Odido")).toBeNull();
    expect(screen.queryByText("Netflix")).toBeNull();
  });
});
