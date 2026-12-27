/**
 * A BANK ROUTE CHOSEN WHERE ENABLE BANKING REACHED, AFTER THE COUNTRY MOVED (onboarding audit,
 * ONB-7, low).
 *
 * Step 1's choice is a reader preference (`welcome-card`). Chosen as "Link a bank" on a Dutch
 * installation, it stays "bank" after Settings → Country and time zone moves the installation to
 * the United States, and step 2 still sends the reader to set up Enable Banking, which does not
 * reach there; step 1 for that country offers the import alone.
 */
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import type { BankRouteAnswer } from "@/lib/bank-route";
import { READER_PREFS } from "@/lib/reader-prefs";

const answer = vi.fn<() => BankRouteAnswer>();
vi.mock("@/lib/bank-route", () => ({ useBankRoute: () => answer() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      preferences: { read: async () => ({ items: {} }), write: async () => ({ items: {} }) },
    },
  };
});

vi.mock("./import-transactions-dialog", () => ({ ImportTransactionsDialog: () => null }));

import { OnboardingCard } from "./onboarding-card";

const FACTS = { hasAccounts: false, hasTransactions: false, bankReady: false, monthSet: false };
const step = (n: number) => document.querySelector<HTMLElement>(`[data-step="${n}"]`)!;

beforeEach(() => {
  window.localStorage.clear();
});

describe("a bank route chosen before the country moved", () => {
  it("does not send a US installation to set up Enable Banking", () => {
    window.localStorage.setItem(READER_PREFS["welcome-card"], "bank");
    answer.mockReturnValue({ route: "simplefin", country: "US" });
    render(<OnboardingCard {...FACTS} onConnectBank={() => {}} />);
    expect(screen.queryByText("Set up Enable Banking")).toBeNull();
    expect(within(step(1)).getByRole("button", { name: "Import a file" })).toBeInTheDocument();
  });
});
