/**
 * The accounts panel prints the totals the server summed in the base (#1850), never a sum of its
 * own: `GET /accounts/summary` converts each currency's total once, and the panel only formats.
 * A dollar account beside a euro one is seeded, with rates the browser does not have, so a total
 * folded here would be the dash.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import type { AccountsSummary } from "@/lib/types";

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [] }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import * as useApi from "@/hooks/use-api";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

/** The figure beside a label: the head's total, or a group's subtotal in its section's head. */
function besideLabel(label: RegExp): string {
  return screen.getByText(label).parentElement!.textContent ?? "";
}

function seed(summary: AccountsSummary, read: Record<string, unknown> = {}) {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [
      {
        id: "a",
        name: "Checking",
        is_manual: false,
        is_active: true,
        currency: "EUR",
        balance: 1000.1,
        iban: "NL01BANK0000000001",
      },
      {
        id: "b",
        name: "Brokerage",
        is_manual: true,
        is_active: true,
        currency: "USD",
        balance: 250,
        iban: "US00X",
      },
    ],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useAccountsSummary).mockReturnValue({
    data: summary,
    isLoading: false,
    ...read,
  } as unknown as ReturnType<typeof useApi.useAccountsSummary>);
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

describe("the accounts panel's totals", () => {
  it("prints the server's total and each group's, equal to it", () => {
    seed({
      base_currency: "EUR",
      count: 2,
      total_base: 1234.56,
      groups: [
        { group: "linked", count: 1, total_base: 1000.1 },
        { group: "manual", count: 1, total_base: 234.46 },
      ],
      converted: true,
      unconvertible_currencies: [],
    });
    expect(besideLabel(/^Total balance · 2 accounts · converted/)).toContain("€1,234.56");
    expect(besideLabel(/^Bank accounts$/)).toContain("€1,000.10");
    expect(besideLabel(/^Manual accounts$/)).toContain("€234.46");
  });

  it("draws the dash for a withheld total and names the currency without a rate", () => {
    seed({
      base_currency: "EUR",
      count: 2,
      total_base: null,
      groups: [
        { group: "linked", count: 1, total_base: 1000.1 },
        { group: "manual", count: 1, total_base: null },
      ],
      converted: true,
      unconvertible_currencies: ["USD"],
    });
    expect(besideLabel(/^Total balance · 2 accounts/)).toContain("—");
    expect(besideLabel(/^Bank accounts$/)).toContain("€1,000.10");
    expect(besideLabel(/^Manual accounts$/)).toContain("—");
    expect(screen.getByText(/Rate for USD unknown/)).toBeInTheDocument();
  });

  it("says it is loading while the server's totals are on their way", () => {
    seed(undefined as unknown as AccountsSummary, { isLoading: true });
    expect(besideLabel(/^Total balance · 2 accounts/)).toContain("Loading");
    expect(besideLabel(/^Total balance · 2 accounts/)).not.toContain("—");
  });

  it("says the totals could not be read, with a retry that reads them again", () => {
    const refetch = vi.fn();
    seed(undefined as unknown as AccountsSummary, { isError: true, refetch });
    expect(screen.getByRole("alert")).toHaveTextContent("This card could not be updated.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });
});
