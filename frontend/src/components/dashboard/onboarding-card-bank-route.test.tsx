/**
 * THE WELCOME CARD OFFERS THE BANK CONNECTION THE COUNTRY HAS (#1799).
 *
 * Enable Banking reaches the EEA and the UK. A US or Canadian installation is offered SimpleFIN
 * Bridge (#1795), which is not built yet, and every other country imports: so where Enable Banking
 * does not reach, step 1 offers the import alone and the card says why — never a button that goes
 * nowhere. The route is the backend's one answer (`GET /region`), stood in for here.
 */
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import type { BankRouteAnswer } from "@/lib/bank-route";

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

describe("where Enable Banking does not reach", () => {
  it("a US installation is offered the import, and pointed to SimpleFIN in Settings", () => {
    answer.mockReturnValue({ route: "simplefin", country: "US" });
    render(<OnboardingCard {...FACTS} onConnectBank={() => {}} />);
    expect(within(step(1)).queryByRole("button", { name: "Link a bank" })).toBeNull();
    expect(within(step(1)).getByRole("button", { name: "Import a file" })).toBeInTheDocument();
    expect(within(step(2)).getByText("Choose a file")).toBeInTheDocument();
    expect(screen.queryByText("Set up Enable Banking")).toBeNull();
    expect(document.querySelector('[data-bank-route="simplefin"]')).toHaveTextContent(
      /SimpleFIN Bridge: set it up under Settings, SimpleFIN Bridge/,
    );
  });

  it("a Japanese installation is told it imports", () => {
    answer.mockReturnValue({ route: "import", country: "JP" });
    render(<OnboardingCard {...FACTS} onConnectBank={() => {}} />);
    expect(within(step(1)).queryByRole("button", { name: "Link a bank" })).toBeNull();
    expect(document.querySelector('[data-bank-route="import"]')).toHaveTextContent(
      "Balance cannot link a bank in Japan yet. Importing a statement works now.",
    );
  });
});

describe("where it does", () => {
  it("a Dutch installation keeps both ways in and says nothing more", () => {
    answer.mockReturnValue({ route: "enable_banking", country: "NL" });
    render(<OnboardingCard {...FACTS} onConnectBank={() => {}} />);
    expect(within(step(1)).getByRole("button", { name: "Link a bank" })).toBeInTheDocument();
    expect(within(step(1)).getByRole("button", { name: "Import a file" })).toBeInTheDocument();
    expect(document.querySelector("[data-bank-route]")).toBeNull();
  });
});
