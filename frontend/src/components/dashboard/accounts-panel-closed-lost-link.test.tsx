/**
 * A closed account asks for no restore (#2172, item 2; #1078).
 *
 * `list_sessions` serves an account no link stands behind as a `database_only` item, and the panel
 * counted every one into "N accounts have lost their bank link" and put "Restore needed" on the
 * card, closed accounts included: the reader was asked to renew a link for an account they closed,
 * and no sync reads a closed account anyway. The closed one is left out; an open one beside it is
 * still counted.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";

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

const OPEN = { id: "acc-open", iban: "NL01BANK0000000001", closed_on: null };
const CLOSED = { id: "acc-closed", iban: "NL02BANK0000000002", closed_on: "2026-08-31" };

beforeEach(() => {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [OPEN, CLOSED].map((a, i) => ({
      ...a,
      name: `Account ${i + 1}`,
      is_manual: false,
      is_active: true,
      counts_in: true,
      currency: "EUR",
      balance: 1000,
    })),
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useAccountsSummary).mockReturnValue({
    data: {
      base_currency: "EUR",
      count: 1,
      total_base: 1000,
      groups: [{ group: "linked", count: 1, total_base: 1000 }],
      converted: false,
      unconvertible_currencies: [],
    },
  } as unknown as ReturnType<typeof useApi.useAccountsSummary>);
});

/** One `database_only` item, the shape `list_sessions` serves an account no link stands behind in. */
function unlinked(...accounts: { id: string; iban: string }[]) {
  return {
    session_id: `db-only:${accounts[0]!.id}`,
    aspsp_name: null,
    aspsp_country: null,
    source: "database_only",
    valid_until: null,
    reconnect_required: true,
    no_accounts_from_bank: false,
    can_disconnect: false,
    accounts: accounts.map((a) => ({
      uid: a.id,
      account_id: a.id,
      name: "J J DE VRIES",
      iban: a.iban,
    })),
  };
}

function serveSessions(sessions: object[]) {
  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: { sessions },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSyncSessions>);
}

function mount() {
  return renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

describe("the restore counter beside a closed account", () => {
  it("counts the open account and leaves the closed one out", () => {
    serveSessions([unlinked(OPEN), unlinked(CLOSED)]);
    mount();
    expect(screen.getByText(/^1 account has lost its bank link$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^restore all 1$/i })).toBeInTheDocument();
  });

  it("counts one where one item holds a closed and an open account", () => {
    serveSessions([unlinked(OPEN, CLOSED)]);
    mount();
    expect(screen.getByText(/^1 account has lost its bank link$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^restore all 1$/i })).toBeInTheDocument();
  });

  it("asks nothing when the only account with no link is closed", () => {
    serveSessions([unlinked(CLOSED)]);
    mount();
    expect(screen.queryByText(/lost (its|their) bank link/)).toBeNull();
    expect(screen.queryByRole("button", { name: /^restore all/i })).toBeNull();
    expect(screen.queryByText(/^Restore needed$/)).toBeNull();
    expect(screen.queryByRole("button", { name: /^restore$/i })).toBeNull();
  });
});
