/**
 * THE ACCOUNTS PANEL COUNTS A SIMPLEFIN INSTALLATION'S BANKS (#2169, item 4).
 *
 * The bank list's heading counted the groups of `/sync/list-sessions` on every route, and that
 * list leaves out the accounts SimpleFIN Bridge syncs (#1795). So a working bridge with two
 * accounts read "0 bank · 2 accounts", the fault #2158 took off the phone's hub. On SimpleFIN the
 * count takes the bridge's institutions too; on Enable Banking it is the sessions' banks as before.
 *
 * The route is `GET /region` and the bridge `GET /simplefin/status`, answered as a server would.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen, waitFor } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import type { AccountRead } from "@/lib/types";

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
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSimpleFinStatus: actual.useSimpleFinStatus,
  };
});

import * as useApi from "@/hooks/use-api";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

type Route = "enable_banking" | "simplefin";

function region(route: Route) {
  return {
    country: route === "simplefin" ? "US" : "NL",
    timezone: "UTC",
    currency: "USD",
    bank_route: route,
    first_weekday: "mon",
    price_index: false,
    chosen: true,
    base_currency: "USD",
    base_currency_fixed: false,
  };
}

/** What `GET /simplefin/status` answers: connected, one account per name under each bank. */
function bridge(institutions: string[][]) {
  return {
    connected: true,
    connected_at: "2026-10-01T09:00:00Z",
    revoked: false,
    revoked_message: null,
    last_sync_at: "2026-10-06T09:00:00Z",
    last_error: null,
    errors: [],
    institutions: institutions.map((accounts, i) => ({
      name: `Bank ${i + 1}`,
      url: null,
      accounts: accounts.map((name) => ({ id: name, name })),
    })),
    history_complete: true,
    requests_last_day: 1,
    request_budget: 24,
    next_request_at: null,
    next_sync_at: null,
    has_manual_accounts: false,
  };
}

const linked = (id: string): AccountRead => ({
  id,
  iban: id,
  name: id,
  balance: 100,
  currency: "USD",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: null,
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: "2026-10-06T09:00:00Z",
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-06T09:00:00Z",
});

async function renderPanel(route: Route, sessions: unknown[], answers: Record<string, unknown>) {
  answerFetches({ "/api/v1/region": region(route), ...answers });
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [linked("sfin_checking"), linked("sfin_savings")],
    isLoading: false,
  } as never);
  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: { sessions, total: sessions.length },
    isLoading: false,
  } as never);
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
  await screen.findByText("Bank links");
  if (route === "simplefin") {
    await waitFor(() => {
      if (!document.querySelector('[data-bank-route="simplefin"]')) throw new Error("no route");
    });
  }
}

/** The heading's count beside "Bank links". */
const heading = () => screen.getByText("Bank links").parentElement?.textContent ?? "";

beforeEach(() => {
  window.localStorage.clear();
});

describe("the accounts panel's bank count", () => {
  it("counts SimpleFIN Bridge's banks on its route, not the sessions it has none of", async () => {
    await renderPanel("simplefin", [], {
      "/api/v1/simplefin/status": bridge([["Checking", "Savings"]]),
    });
    await waitFor(() => expect(heading()).toContain("1 bank · 2 accounts"));
    expect(heading()).not.toContain("0 bank");
  });

  it("gives a dash, not a zero, while the bridge's state cannot be read", async () => {
    await renderPanel("simplefin", [], { "/api/v1/simplefin/status": NO_ANSWER });
    await waitFor(() => expect(heading()).toContain("— bank · 2 accounts"));
  });

  it("counts Enable Banking's banks on its route, and asks SimpleFIN nothing", async () => {
    const session = {
      session_id: "s-1",
      aspsp_name: "ING",
      aspsp_country: "NL",
      psu_type: "personal",
      valid_until: "2026-12-01T00:00:00Z",
      accounts: [],
      can_disconnect: true,
      reconnect_required: false,
      no_accounts_from_bank: false,
      source: "session",
    };
    await renderPanel("enable_banking", [session], {});
    expect(heading()).toContain("1 bank · 2 accounts");
  });
});
