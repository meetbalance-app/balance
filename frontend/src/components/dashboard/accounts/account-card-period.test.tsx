import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render } from "@/test/render";
import * as useApi from "@/hooks/use-api";
import { usePublishScreenPeriod } from "@/lib/screen-period";
import type { AccountRead } from "@/lib/types";

import { AccountCard } from "./account-card";

/**
 * ONE ACCOUNT'S BALANCE OVER THE APP'S PERIOD (#1078, F6). Her answer of 20 September 2026: the
 * line follows the app's own period picker and has no choice of its own, and the fixed ninety days
 * go. The card opens over a screen, so it reads the period that screen publishes; with none, it is
 * this month so far.
 */

/* Listed by name, as in `account-card.test.tsx`: nothing here opens the drawer. */
vi.mock("@/hooks/use-api", () => ({
  useUpdateAccount: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
  useReconcile: () => ({ data: undefined, isLoading: false }),
  useBalanceHistory: () => ({ data: [], isLoading: false }),
  useBalanceTrend: vi.fn(),
  useInvestments: () => ({ data: [], isLoading: false }),
  useSettlementCandidates: () => ({ data: [], isLoading: false }),
  useSyncStatus: () => ({ data: undefined }),
  useAccountsSummary: () => ({ data: undefined }),
  useRegionOptions: () => ({ data: undefined }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => vi.fn(),
}));

const account: AccountRead = {
  id: "card",
  iban: "1c1c1c1c-1111-2222-3333-444444444444",
  name: "ICS Visa",
  balance: -250,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: "card",
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: "2026-09-25T06:00:00Z",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function trend(points: { date: string; balance: number }[]) {
  vi.mocked(useApi.useBalanceTrend).mockReturnValue({
    data: points,
  } as unknown as ReturnType<typeof useApi.useBalanceTrend>);
}

/** A screen with a period picker, publishing what it shows: the dashboard's half of this. */
function August({ children }: { children: ReactNode }) {
  usePublishScreenPeriod({ from_date: "2026-08-01", to_date: "2026-08-31", label: "August 2026" });
  return <>{children}</>;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 8, 25, 12));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("one account's balance line follows the app's period (#1078, F6)", () => {
  it("asks for the screen's period, draws only its days, and names it as the picker does", () => {
    trend([
      { date: "2026-07-31", balance: 9999 },
      { date: "2026-08-10", balance: 120 },
      { date: "2026-08-20", balance: 690 },
      { date: "2026-09-01", balance: 5555 },
    ]);
    const { container } = render(
      <August>
        <AccountCard account={account} />
      </August>,
    );
    // From 1 August to today is what the route is asked for; the days after 31 August go here.
    expect(useApi.useBalanceTrend).toHaveBeenLastCalledWith("card", true, 55);
    const text = container.textContent ?? "";
    expect(text).toContain("August 2026");
    expect(text).not.toContain("Last 90 days");
    // Lowest and highest come off the days the line draws, so July's and September's do not.
    expect(text).toMatch(/lowest\s*€\s?120/);
    expect(text).toMatch(/highest\s*€\s?690/);
    expect(text).not.toMatch(/9[.,]?999|5[.,]?555/);
  });

  it("takes this month so far where no screen names a period", () => {
    trend([
      { date: "2026-08-31", balance: 9999 },
      { date: "2026-09-02", balance: 300 },
      { date: "2026-09-20", balance: 410 },
    ]);
    const { container } = render(<AccountCard account={account} />);
    expect(useApi.useBalanceTrend).toHaveBeenLastCalledWith("card", true, 24);
    const text = container.textContent ?? "";
    expect(text).toContain("September 2026");
    expect(text).not.toMatch(/9[.,]?999/);
  });
});
