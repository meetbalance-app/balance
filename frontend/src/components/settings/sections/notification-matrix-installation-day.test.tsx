/**
 * The notification forecast's twelve months start in the installation's month, not the browser's
 * (#2118, item 2).
 *
 * The browser's clock is pinned on 31 December 2025 at 23:30 and the installation's day is
 * 1 January 2026. A monthly bill due on the 15th from January on falls in every month of the
 * installation's window, January to December 2026: twelve messages. The browser's window,
 * December 2025 to November 2026, held eleven.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";

vi.mock("@/lib/dates", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  installationToday: () => new Date(2026, 0, 1),
  todayIso: () => "2026-01-01",
}));

vi.mock("@/lib/api", () => ({
  api: {
    notifications: {
      listSubscriptions: async () => [
        {
          id: 7,
          endpoint: "https://push.invalid/phone",
          user_agent: null,
          triggers: "upcoming_bill",
          is_active: true,
        },
      ],
      updateTriggers: vi.fn(),
      testPush: vi.fn(),
    },
  },
}));
vi.mock("@/hooks/queries/system", () => ({
  useSystemConfig: () => ({ data: { low_balance_threshold: 25, low_balance_auto: true } }),
  useUpdateSystemConfig: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/queries/dashboard", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/dashboard")>()),
  useRecurringExpenses: () => ({
    data: [{ cadence: "monthly", next_expected_date: "2026-01-15", is_active: true }],
  }),
}));
vi.mock("@/hooks/queries/budgets", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/budgets")>()),
  useBudgetEnvelopes: () => ({ data: { items: [] } }),
}));
vi.mock("@/hooks/use-web-push", () => ({
  useWebPush: () => ({
    state: {
      supported: true,
      enabled: true,
      vapidKey: "k",
      permission: "granted",
      subscribed: true,
      subscriptionId: 7,
      loading: false,
      triggers: "upcoming_bill",
    },
    subscribe: vi.fn(),
    unsubscribe: vi.fn(),
    updateTriggers: vi.fn(),
  }),
}));

import { NotificationMatrixSection } from "./notification-matrix";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2025, 11, 31, 23, 30));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the notification forecast at the turn of the installation's year", () => {
  it("counts and names the twelve months from January 2026", async () => {
    renderWithI18n(<NotificationMatrixSection />);

    expect(await screen.findByText("12 messages")).toBeInTheDocument();
    expect(screen.getByText("Per month · Jan 2026 – Dec 2026")).toBeInTheDocument();
  });
});
