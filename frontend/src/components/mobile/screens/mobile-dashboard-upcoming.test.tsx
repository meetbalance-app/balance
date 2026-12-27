/**
 * The phone's Next payments are the forecast's, at the forecast's price (#1717).
 *
 * THE DEFECT. The card took the recurring set itself and priced each bill `last ?? average`, and it
 * listed every bill with a next date, however far off. The backend has one price per bill
 * (`recurring_expenses.projected_bill`, #1334: the average, or the last amount when it rose
 * or the reader keeps a profile for it) and one answer to "still due this month"
 * (`bills_due`), and the forecast's `upcoming_recurring` carries both. The desktop's
 * Recurring card reads that list and stops at the end of the month; the phone now does the same.
 *
 * Synthetic, as the issue states it: a bill averaging 50 whose last charge was 45 — the desktop says
 * 50, the phone said 45 — and a bill due after this month, which the phone listed and the desktop
 * does not. The recurring set below carries the same two bills, so the old card had them to draw.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";

const state = {
  recurring: [] as unknown[],
  forecast: undefined as unknown,
};

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: "authenticated" }) }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useRecurringExpenses: () => ({ data: state.recurring, isLoading: false, isError: false }),
    useForecast: () => ({ data: state.forecast, isLoading: false, isError: false }),
    useAccounts: () => ({
      data: [{ id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" }],
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileDashboard } from "./mobile-dashboard";

/** A detected bill as `/recurring` sends it: average 50, last 45, as the issue states it. */
const recurringBill = (label: string, next: string, average: number, last: number) => ({
  key_kind: "counterparty",
  key_value: label,
  label,
  is_active: true,
  is_subscription: false,
  next_expected_date: next,
  average_amount: average,
  last_amount: last,
  monthly_equivalent: average,
});

/** The section's rows as [label, amount], read off the title's own card. */
function rows(): [string, string][] {
  const card = screen.getByText(en.mobile.upcomingTitle).closest(".p-5");
  if (!card) throw new Error("the Next payments card has no frame");
  return Array.from(card.querySelectorAll<HTMLElement>(".font-semibold.text-\\[13px\\]")).map(
    (label) => [
      label.textContent ?? "",
      label.closest(".justify-between")?.lastElementChild?.textContent ?? "",
    ],
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 15, 12));
  state.recurring = [
    recurringBill("Energy", "2026-10-20", 50, 45),
    recurringBill("Gym", "2026-11-03", 30, 30),
  ];
  state.forecast = {
    month: "2026-10",
    days_total: 31,
    days_elapsed: 15,
    based_on_months: 3,
    confidence_level: "medium",
    // The forecast's own list: priced by `projected_bill`. The second entry lies past the
    // month's end — the server keeps it out already; the card must not rely on that.
    upcoming_recurring: [
      { label: "Energy", amount: 50, expected_date: "2026-10-20", category_id: null },
      { label: "Gym", amount: 30, expected_date: "2026-11-03", category_id: null },
    ],
  };
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's Next payments (#1717)", () => {
  it("prices a bill at the forecast's amount, not at its last charge", () => {
    render(<MobileDashboard />);
    expect(rows()).toContainEqual(["Energy", `−${formatEur(50, "row")}`]);
    expect(rows()).not.toContainEqual(["Energy", `−${formatEur(45, "row")}`]);
  });

  it("lists nothing due after the end of this month", () => {
    render(<MobileDashboard />);
    expect(rows().map(([label]) => label)).toEqual(["Energy"]);
  });

  it("keeps a bill whose day has passed and that has not been booked", () => {
    // No lower bound (#1639): the forecast keeps a bill until the bank books it.
    state.forecast = {
      ...(state.forecast as object),
      upcoming_recurring: [
        { label: "Rent", amount: 900, expected_date: "2026-10-04", category_id: null },
      ],
    };
    render(<MobileDashboard />);
    expect(rows()).toEqual([["Rent", `−${formatEur(900, "row")}`]]);
  });

  it("adds the bills in whole cents, not in floats (#1850)", () => {
    // 0.57 + 0.5 + 0.43 is 1.4999999999999998 in floats, which a whole-unit figure prints as 1.
    state.forecast = {
      ...(state.forecast as object),
      upcoming_recurring: [
        { label: "A", amount: 0.57, expected_date: "2026-10-16", category_id: null },
        { label: "B", amount: 0.5, expected_date: "2026-10-17", category_id: null },
        { label: "C", amount: 0.43, expected_date: "2026-10-18", category_id: null },
      ],
    };
    render(<MobileDashboard />);
    const card = screen.getByText(en.mobile.upcomingTitle).closest(".p-5");
    expect(card?.textContent).toContain(`${formatEur(1.5, "row")} · 3 payments`);
  });
});
