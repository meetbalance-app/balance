/**
 * A hand-kept account on the phone is written in its own currency, and its goal is measured in the
 * base (#2004).
 *
 * The phone's Manual accounts list printed a dollar pot's balance with the base's sign ("€250.00"
 * for $250), and set that dollar figure against a goal the server keeps in the base, so the ring
 * and the percentage compared dollars with euros. The balance now carries the account's currency;
 * the goal line is the server's (`GET /dashboard/savings-goals`, the balance converted once), as on
 * the desktop's Savings goals card, and a balance the server could not convert is the dash.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";

import { formatEur } from "@/lib/utils";
import type { SavingsGoal } from "@/lib/types";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

const params = new URLSearchParams("s=manual");
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => params,
}));

import * as useApi from "@/hooks/use-api";
import { MobileSettings } from "./mobile-settings";

const POT = {
  id: "acc-usd",
  name: "Dollar pot",
  is_manual: true,
  balance: 250,
  currency: "USD",
  savings_goal: 1000,
};

function goal(over: Partial<SavingsGoal>): SavingsGoal {
  return {
    base_currency: "EUR",
    account_id: "acc-usd",
    name: "Dollar pot",
    current_balance: 230,
    goal: 1000,
    progress: 0.23,
    target_date: null,
    months_remaining: null,
    required_monthly: null,
    recent_monthly_rate: null,
    projected_completion: null,
    on_track: null,
    ...over,
  };
}

function serve(goals: SavingsGoal[]) {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [POT],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useSavingsGoals).mockReturnValue({
    data: goals,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSavingsGoals>);
}

function renderScreen() {
  return render(
    <ConfirmProvider>
      <MobileSettings />
    </ConfirmProvider>,
  );
}

beforeEach(() => {
  window.innerWidth = 392;
});

describe("a hand-kept account in another currency, on the phone (#2004)", () => {
  it("prints its balance in its own currency", () => {
    serve([goal({})]);
    renderScreen();
    expect(screen.getByText(formatEur(250, "exact", "USD"))).toBeInTheDocument();
    expect(screen.queryByText(formatEur(250, "exact", "EUR"))).toBeNull();
  });

  it("measures the goal on the server's balance in the base, not the dollars against euros", () => {
    serve([goal({})]);
    const { container } = renderScreen();
    expect(container.textContent).toContain(
      `${formatEur(230, "row", "EUR")} / ${formatEur(1000, "row", "EUR")}`,
    );
    expect(screen.getByText("23%")).toBeInTheDocument();
    expect(screen.queryByText("25%")).toBeNull();
  });

  it("says a balance the server could not convert with the dash, and no percentage", () => {
    serve([goal({ current_balance: null, progress: null })]);
    const { container } = renderScreen();
    expect(container.textContent).toContain(`— / ${formatEur(1000, "row", "EUR")}`);
    expect(container.textContent).not.toMatch(/\d%/);
  });
});
