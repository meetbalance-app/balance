/**
 * The SimpleFIN Bridge topic (#1795): three numbered steps until it is connected, ticked lines per
 * institution once it is, "Sync now" in the working block, and a disconnect that says the access
 * is revoked at SimpleFIN itself. A refused claim says the token may have leaked. And (#1838) an
 * account imported by hand before the connection is linked to its SimpleFIN account from the
 * working block: the text button at the right of the account's row, the list of manual accounts
 * in its currency under it, her confirmation, and the ticked line after.
 */
import { within } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import type { SimpleFinStatus } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const connect = vi.fn();
const syncNow = vi.fn();
const disconnect = vi.fn();
const link = vi.fn();
const confirmAnswer = vi.fn();
const refetch = vi.fn();
let status: SimpleFinStatus;

vi.mock("@/hooks/use-api", () => ({
  useSimpleFinStatus: () => ({ data: status, isLoading: false, isError: false, refetch }),
  useConnectSimpleFin: () => ({ mutateAsync: connect, isPending: false }),
  useSyncSimpleFin: () => ({ mutateAsync: syncNow, isPending: false }),
  useDisconnectSimpleFin: () => ({ mutateAsync: disconnect, isPending: false }),
  useLinkSimpleFinAccount: () => ({ mutateAsync: link, isPending: false }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => confirmAnswer,
}));

import { SIMPLEFIN_BRIDGE_URL, SIMPLEFIN_CREATE_URL, SimpleFinSection } from "./simplefin";

const s = en.settings.simplefin;

function notConnected(): SimpleFinStatus {
  return {
    connected: false,
    connected_at: null,
    revoked: false,
    revoked_message: null,
    last_sync_at: null,
    last_error: null,
    errors: [],
    institutions: [],
    history_complete: false,
    requests_last_day: 0,
    request_budget: 20,
    next_request_at: null,
    next_sync_at: null,
    has_manual_accounts: false,
  };
}

function connected(): SimpleFinStatus {
  return {
    ...notConnected(),
    connected: true,
    connected_at: "2026-09-29T19:02:11Z",
    last_sync_at: new Date(Date.now() - 2 * 3600 * 1000).toISOString(),
    institutions: [
      {
        name: "Chase Bank",
        url: "https://www.chase.com",
        accounts: [
          {
            account_id: "a",
            name: "TOTAL CHECKING",
            currency: "USD",
            last_synced: null,
            linked: null,
            link_candidates: [],
          },
          {
            account_id: "b",
            name: "Freedom Unlimited",
            currency: "USD",
            last_synced: null,
            linked: null,
            link_candidates: [],
          },
        ],
      },
    ],
    requests_last_day: 3,
  };
}

beforeEach(() => {
  status = notConnected();
  connect.mockReset();
  syncNow.mockReset();
  disconnect.mockReset();
  link.mockReset();
  confirmAnswer.mockReset();
  // The status as the server holds it now: the one in `status` unless a test says otherwise.
  refetch.mockReset();
  refetch.mockImplementation(async () => ({ data: status }));
  window.localStorage.clear();
});

afterEach(() => window.localStorage.clear());

describe("before it is connected", () => {
  it("draws the three steps, with the links to SimpleFIN Bridge", () => {
    render(<SimpleFinSection />);
    expect(screen.getByText(s.step1)).toBeTruthy();
    expect(screen.getByText(s.step2)).toBeTruthy();
    expect(screen.getByLabelText(s.step3)).toBeTruthy();
    expect(screen.getByRole("link", { name: s.openBridge }).getAttribute("href")).toBe(
      SIMPLEFIN_BRIDGE_URL,
    );
    expect(screen.getByRole("link", { name: s.createToken }).getAttribute("href")).toBe(
      SIMPLEFIN_CREATE_URL,
    );
    // Nothing to connect with yet.
    expect((screen.getByRole("button", { name: s.connect }) as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  it("sends the pasted token, trimmed, and keeps it out of sight", async () => {
    connect.mockResolvedValue(connected());
    render(<SimpleFinSection />);
    const field = screen.getByLabelText(s.step3) as HTMLInputElement;
    expect(field.type).toBe("password");
    await userEvent.type(field, "  aHR0cHM6Ly9icmlkZ2UuZXhhbXBsZQ==  ");
    await userEvent.click(screen.getByRole("button", { name: s.connect }));
    expect(connect).toHaveBeenCalledWith("aHR0cHM6Ly9icmlkZ2UuZXhhbXBsZQ==");
    expect(await screen.findByText(s.connected)).toBeTruthy();
  });

  it("says the token may have leaked when SimpleFIN refused the claim", async () => {
    connect.mockRejectedValue(
      new ApiError(400, "SimpleFIN refused this setup token", "simplefin.token_claimed"),
    );
    render(<SimpleFinSection />);
    await userEvent.type(screen.getByLabelText(s.step3), "dG9rZW4=");
    await userEvent.click(screen.getByRole("button", { name: s.connect }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(s.refused.tokenClaimed);
    expect(s.refused.tokenClaimed).toContain("may have leaked");
  });

  it("names an unknown refusal plainly", async () => {
    connect.mockRejectedValue(new ApiError(500, "boom"));
    render(<SimpleFinSection />);
    await userEvent.type(screen.getByLabelText(s.step3), "dG9rZW4=");
    await userEvent.click(screen.getByRole("button", { name: s.connect }));
    expect((await screen.findByRole("alert")).textContent).toContain(s.refused.other);
  });
});

describe("once it is connected", () => {
  it("ticks each institution with its accounts, and offers Sync now", async () => {
    status = connected();
    syncNow.mockResolvedValue({});
    render(<SimpleFinSection />);
    expect(screen.getByText("Chase Bank")).toBeTruthy();
    expect(screen.getByText("TOTAL CHECKING · Freedom Unlimited")).toBeTruthy();
    expect(screen.getByText("3 of 20 requests in the last 24 hours")).toBeTruthy();
    expect(screen.queryByLabelText(s.step3)).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(syncNow).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(s.syncStarted)).toBeTruthy();
  });

  it("says why Sync now did not start", async () => {
    status = connected();
    syncNow.mockRejectedValue(new ApiError(429, "limit", "simplefin.budget_spent"));
    render(<SimpleFinSection />);
    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(await screen.findByText(s.syncRefused.budget)).toBeTruthy();
  });

  it("shows the bridge's own errors, cleaned by the server", () => {
    status = {
      ...connected(),
      errors: [
        {
          code: "con.auth",
          message: "Authentication failed",
          institution: "Chase Bank",
          account_name: null,
        },
      ],
    };
    render(<SimpleFinSection />);
    expect(screen.getByText("Authentication failed")).toBeTruthy();
  });

  it("says the sync stopped when SimpleFIN refused the access, and offers no Sync now", () => {
    status = { ...connected(), revoked: true, revoked_message: "refused" };
    render(<SimpleFinSection />);
    expect(screen.getByRole("alert").textContent).toContain(s.revokedTitle);
    expect(screen.queryByRole("button", { name: s.syncNow })).toBeNull();
  });

  it("disconnects only after the question, and says where the access is revoked", async () => {
    status = connected();
    confirmAnswer.mockResolvedValue(false);
    render(<SimpleFinSection />);
    expect(screen.getByText(s.disconnectHint, { exact: false })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: s.disconnect }));
    expect(disconnect).not.toHaveBeenCalled();

    confirmAnswer.mockResolvedValue(true);
    disconnect.mockResolvedValue(undefined);
    await userEvent.click(screen.getByRole("button", { name: s.disconnect }));
    expect(disconnect).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(s.disconnected)).toBeTruthy();
  });
});

type SyncedAccount = SimpleFinStatus["institutions"][number]["accounts"][number];

/** `connected()` with a manual account somewhere, and each account changed by `change`. */
function eachAccount(change: (account: SyncedAccount) => SyncedAccount): SimpleFinStatus {
  const base = connected();
  return {
    ...base,
    has_manual_accounts: true,
    institutions: base.institutions.map((institution) => ({
      ...institution,
      accounts: institution.accounts.map(change),
    })),
  };
}

/** Two accounts new at SimpleFIN, both in USD, and the two manual USD accounts the reader kept
 *  before: the statement account, and a jar with nothing on it yet. */
function withAStatementAccount(): SimpleFinStatus {
  const candidates = [
    {
      account_id: "m1",
      name: "Chase checking",
      transactions: 312,
      first_booking: "2025-01-02",
      last_booking: "2026-09-29",
    },
    {
      account_id: "m2",
      name: "Cash jar",
      transactions: 0,
      first_booking: null,
      last_booking: null,
    },
  ];
  return eachAccount((account) => ({ ...account, link_candidates: candidates }));
}

/** The button in TOTAL CHECKING's row of the working block. */
function openOnChecking(name: string): HTMLElement {
  const row = screen.getByText("TOTAL CHECKING", { selector: "li *" }).closest("li");
  if (!row) throw new Error("no row for TOTAL CHECKING");
  return within(row).getByRole("button", { name });
}

/** TOTAL CHECKING after it took the statement account over. */
function linkedTo(name: string, historyFrom: string): SimpleFinStatus {
  return eachAccount((account) =>
    account.name === "TOTAL CHECKING"
      ? { ...account, linked: { name, history_from: historyFrom } }
      : account,
  );
}

describe("linking an account imported before SimpleFIN (#1838)", () => {
  const l = s.link;

  it("offers the text button at the right of the account's row, and unfolds the list under it", async () => {
    status = withAStatementAccount();
    render(<SimpleFinSection />);
    // One per account SimpleFIN brought, in its own row.
    expect(screen.getAllByRole("button", { name: l.open })).toHaveLength(2);
    expect(screen.queryByRole("radio")).toBeNull();

    await userEvent.click(openOnChecking(l.open));
    const list = screen.getByRole("radiogroup", { name: l.open });
    expect(within(list).getAllByRole("radio")).toHaveLength(2);
    expect(within(list).getByText("Chase checking")).toBeTruthy();
    // The months as the app writes them in English (its English is en-GB until a country is set).
    expect(within(list).getByText("312 transactions · Jan 2025 – Sept 2026")).toBeTruthy();
    expect(within(list).getByText("0 transactions")).toBeTruthy();
    // Link only once a choice is made.
    const go = screen.getByRole("button", { name: l.confirm }) as HTMLButtonElement;
    expect(go.disabled).toBe(true);
    await userEvent.click(within(list).getByRole("radio", { name: /Chase checking/ }));
    expect(go.disabled).toBe(false);

    await userEvent.click(screen.getByRole("button", { name: en.common.cancel }));
    expect(screen.queryByRole("radiogroup")).toBeNull();
    expect(link).not.toHaveBeenCalled();
  });

  it("asks first, in her words, and links only on yes", async () => {
    status = withAStatementAccount();
    render(<SimpleFinSection />);
    await userEvent.click(openOnChecking(l.open));
    await userEvent.click(screen.getByRole("radio", { name: /Chase checking/ }));

    confirmAnswer.mockResolvedValue(false);
    await userEvent.click(screen.getByRole("button", { name: l.confirm }));
    expect(confirmAnswer).toHaveBeenCalledWith({
      title: "Link to \u2018Chase checking\u2019?",
      message:
        "TOTAL CHECKING takes over the 312 transactions and imports of \u2018Chase checking\u2019. " +
        "After that it's one account. This can't be undone.",
      confirmLabel: "Link",
    });
    expect(link).not.toHaveBeenCalled();

    confirmAnswer.mockResolvedValue(true);
    link.mockResolvedValue(linkedTo("Chase checking", "2025-01-02"));
    await userEvent.click(screen.getByRole("button", { name: l.confirm }));
    expect(link).toHaveBeenCalledWith({ accountId: "a", manualAccountId: "m1" });
  });

  it("says what it is linked to after, with where the history starts, and offers no button", () => {
    status = linkedTo("Chase checking", "2025-01-02");
    render(<SimpleFinSection />);
    expect(
      screen.getByText("Linked to \u2018Chase checking\u2019 \u00b7 history from 2 Jan 2025"),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: l.open })).toBeNull();
  });

  it("says so in one line when the only manual accounts are in another currency", () => {
    status = { ...connected(), has_manual_accounts: true };
    render(<SimpleFinSection />);
    expect(screen.queryByRole("button", { name: l.open })).toBeNull();
    // One line per account in its own currency, in place of the button.
    expect(screen.getAllByText("No manual account in USD to link to.")).toHaveLength(2);
  });

  it("shows nothing at all when there is no manual account", () => {
    status = connected();
    render(<SimpleFinSection />);
    expect(screen.queryByRole("button", { name: l.open })).toBeNull();
    expect(screen.queryByText(/No manual account in/)).toBeNull();
  });

  it("says why a link was refused", async () => {
    status = withAStatementAccount();
    confirmAnswer.mockResolvedValue(true);
    link.mockRejectedValue(new ApiError(409, "busy", "simplefin.busy"));
    render(<SimpleFinSection />);
    await userEvent.click(openOnChecking(l.open));
    await userEvent.click(screen.getByRole("radio", { name: /Chase checking/ }));
    await userEvent.click(screen.getByRole("button", { name: l.confirm }));
    expect(await screen.findByText(s.syncRefused.busy)).toBeTruthy();
  });

  it("says all of it in Dutch", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    status = withAStatementAccount();
    confirmAnswer.mockResolvedValue(false);
    const { unmount } = render(<SimpleFinSection />);
    await screen.findAllByRole("button", { name: "Koppel aan een bestaande rekening" });
    await userEvent.click(openOnChecking("Koppel aan een bestaande rekening"));
    expect(screen.getByText("312 transacties \u00b7 jan 2025 \u2013 sep 2026")).toBeTruthy();
    await userEvent.click(screen.getByRole("radio", { name: /Chase checking/ }));
    await userEvent.click(screen.getByRole("button", { name: "Koppelen" }));
    expect(confirmAnswer).toHaveBeenCalledWith({
      title: "Koppelen aan \u2018Chase checking\u2019?",
      message:
        "TOTAL CHECKING neemt de 312 transacties en imports van \u2018Chase checking\u2019 over. " +
        "Daarna is het \u00e9\u00e9n rekening. Dit kun je niet ongedaan maken.",
      confirmLabel: "Koppelen",
    });
    unmount();

    status = linkedTo("Chase checking", "2025-01-02");
    render(<SimpleFinSection />);
    expect(
      await screen.findByText(
        "Gekoppeld aan \u2018Chase checking\u2019 \u00b7 geschiedenis vanaf 2 jan 2025",
      ),
    ).toBeTruthy();
  });

  it("says the empty line in Dutch", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    status = { ...connected(), has_manual_accounts: true };
    render(<SimpleFinSection />);
    expect(
      await screen.findAllByText("Geen handmatige rekening in USD om aan te koppelen."),
    ).toHaveLength(2);
  });
});

/* WHEN THE DAY'S REQUESTS ARE SPENT, THE PAGE SAYS WHEN (#2053). The server serves
   `next_request_at` once the twenty requests of the last 24 hours are used, and the self-hosting
   guide promises the page says when the next one is allowed. It said "later today" in the refusal
   and nothing at all in the status line. The time is the installation's, written the way
   `next_sync_at` is written beside it. */
describe("when SimpleFIN's daily requests are spent", () => {
  const AGAIN = "2026-10-05T16:30:00Z";

  function spent(nextRequestAt: string | null): SimpleFinStatus {
    return {
      ...connected(),
      requests_last_day: 20,
      request_budget: 20,
      next_request_at: nextRequestAt,
    };
  }

  it("names the time in the requests line", () => {
    status = spent(AGAIN);
    render(<SimpleFinSection />);
    const line = screen.getByText(/^20 of 20 requests in the last 24 hours/);
    expect(line.textContent).toBe(
      `20 of 20 requests in the last 24 hours · requests again from ${formatDateTime(AGAIN)}`,
    );
  });

  it("adds nothing to the requests line while requests are left", () => {
    status = connected();
    render(<SimpleFinSection />);
    expect(screen.getByText("3 of 20 requests in the last 24 hours")).toBeTruthy();
    expect(screen.queryByText(/requests again from/)).toBeNull();
  });

  it("names the time when Sync now is refused", async () => {
    status = spent(AGAIN);
    syncNow.mockRejectedValue(new ApiError(429, "limit", "simplefin.budget_spent"));
    render(<SimpleFinSection />);
    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(
      await screen.findByText(
        `SimpleFIN's daily limit is reached. The next sync can run from ${formatDateTime(AGAIN)}.`,
      ),
    ).toBeTruthy();
  });

  it("asks the server again when the cached status has no time yet", async () => {
    status = { ...spent(null), requests_last_day: 19 };
    refetch.mockResolvedValue({ data: spent(AGAIN) });
    syncNow.mockRejectedValue(new ApiError(429, "limit", "simplefin.budget_spent"));
    render(<SimpleFinSection />);
    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(
      await screen.findByText(
        `SimpleFIN's daily limit is reached. The next sync can run from ${formatDateTime(AGAIN)}.`,
      ),
    ).toBeTruthy();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("keeps the sentence without a time when neither answer has one", async () => {
    status = spent(null);
    syncNow.mockRejectedValue(new ApiError(429, "limit", "simplefin.budget_spent"));
    render(<SimpleFinSection />);
    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(await screen.findByText(s.syncRefused.budget)).toBeTruthy();
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("says it in Dutch", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    status = spent(AGAIN);
    syncNow.mockRejectedValue(new ApiError(429, "limit", "simplefin.budget_spent"));
    render(<SimpleFinSection />);
    const button = await screen.findByRole("button", { name: "Nu syncen" });
    // Only now is the Dutch dictionary active, and with it the Dutch clock.
    const when = formatDateTime(AGAIN);
    expect(screen.getByText(/^20 van 20 verzoeken in de afgelopen 24 uur/).textContent).toBe(
      `20 van 20 verzoeken in de afgelopen 24 uur · nieuwe verzoeken vanaf ${when}`,
    );
    await userEvent.click(button);
    expect(
      await screen.findByText(
        `De daglimiet van SimpleFIN is bereikt. De volgende sync kan vanaf ${when}.`,
      ),
    ).toBeTruthy();
  });

  it("leaves the other refusals as they were", async () => {
    status = spent(AGAIN);
    syncNow.mockRejectedValue(new ApiError(409, "busy", "simplefin.busy"));
    render(<SimpleFinSection />);
    await userEvent.click(screen.getByRole("button", { name: s.syncNow }));
    expect(await screen.findByText(s.syncRefused.busy)).toBeTruthy();
    expect(refetch).not.toHaveBeenCalled();
  });
});
