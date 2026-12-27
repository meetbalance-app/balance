/**
 * A failed refresh keeps the accounts and their total on the panel (#2087), as it does on the
 * dashboard's cards: the figures stay with a line saying when they were last brought up to date,
 * and the error state is for a read with nothing to show yet. The panel kept its accounts on a
 * failed refresh before, and said nothing about their age.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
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
import en from "@/lib/i18n/messages/en.json";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const ACCOUNTS = [
  {
    id: "a",
    name: "Checking",
    is_manual: false,
    is_active: true,
    currency: "EUR",
    balance: 1000.1,
    iban: "NL01BANK0000000001",
  },
];

const SUMMARY: AccountsSummary = {
  base_currency: "EUR",
  count: 1,
  total_base: 1000.1,
  groups: [{ group: "linked", count: 1, total_base: 1000.1 }],
  converted: false,
  unconvertible_currencies: [],
};

const [before = "", after = ""] = en.common.staleSince.split("{time}");
const STALE_LINE = (text: string) => text.startsWith(before) && text.endsWith(after);

function seed(
  accounts: { data?: unknown; isError?: boolean },
  summary: { data?: unknown; isError?: boolean },
) {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    isLoading: false,
    refetch: vi.fn(),
    dataUpdatedAt: accounts.data === undefined ? 0 : Date.now() - 60_000,
    ...accounts,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useAccountsSummary).mockReturnValue({
    isLoading: false,
    refetch: vi.fn(),
    dataUpdatedAt: summary.data === undefined ? 0 : Date.now() - 60_000,
    ...summary,
  } as unknown as ReturnType<typeof useApi.useAccountsSummary>);
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

describe("the accounts panel when a refresh fails", () => {
  it("keeps the accounts it showed, with the line", () => {
    seed({ data: ACCOUNTS, isError: true }, { data: SUMMARY });

    expect(screen.getByText("Checking")).toBeInTheDocument();
    expect(screen.getByText(STALE_LINE)).toBeInTheDocument();
    expect(screen.queryByText(en.common.loadError)).not.toBeInTheDocument();
  });

  it("keeps the total it showed, with the line", () => {
    seed({ data: ACCOUNTS }, { data: SUMMARY, isError: true });

    expect(screen.getByText(/^Total balance · 1 account/).parentElement!.textContent).toContain(
      "€1,000.10",
    );
    expect(screen.getByText(STALE_LINE)).toBeInTheDocument();
    expect(screen.queryByText(en.common.loadError)).not.toBeInTheDocument();
  });

  it("draws no line while every read answers", () => {
    seed({ data: ACCOUNTS }, { data: SUMMARY });

    expect(screen.queryByText(STALE_LINE)).not.toBeInTheDocument();
  });

  it("draws the error state when the accounts read fails with nothing to show", () => {
    seed({ isError: true }, {});

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(STALE_LINE)).not.toBeInTheDocument();
  });
});
