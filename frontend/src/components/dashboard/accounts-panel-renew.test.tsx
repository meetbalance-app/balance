/**
 * "Renew link" renews the link. It used to open the add-a-bank dialog.
 *
 * THE DEFECT THIS PINS, and it is the kind that looks like a feature. The row menu's renew action
 * called `openConnect(false)` — the picker — so a reader whose consent was expiring was asked to
 * find, in a list of every supported bank, the one they had already chosen. And when the provider
 * refused the renewal there was nothing at all: no sentence, no code, not even a console line. A
 * refusal and a dialog that had simply opened were the same event on screen.
 *
 * Two assertions, because either alone passes on the broken version: the renewal has to be STARTED
 * with the bank the reader already has, and a refusal has to SAY so.
 *
 * `aspsp_name` and not the display name: the panel normalises bank names for reading, and sending
 * a normalised name back would name a bank the provider does not have.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import { within } from "@testing-library/react";

import { renderWithI18n, screen, waitFor } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

const startBankReconnect = vi.fn();

vi.mock("@/hooks/use-fx-ready", () => ({ useFxReady: () => ({ rates: {}, missing: [] }) }));
vi.mock("@/lib/reconnect-bank", () => ({
  startBankReconnect: (...args: unknown[]) => startBankReconnect(...args),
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

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/region": NO_ANSWER, "/api/v1/sync/list-aspsps": NO_ANSWER }),
);

/* TWO CONSENTS UNDER ONE BANK, ending on different days. The renewal is about the one that ends
   the reader's access FIRST, and a seed with one consent cannot tell a correct choice from an
   arbitrary one. */
const SOONEST = "sess-soonest";
const LATER = "sess-later";

beforeEach(() => {
  startBankReconnect.mockReset();
  startBankReconnect.mockResolvedValue({ ok: true });

  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [
      {
        id: "acc-1",
        name: "Betaalrekening",
        is_manual: false,
        is_active: true,
        currency: "EUR",
        balance: 100,
        iban: "NL01BANK0000000001",
      },
    ],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);

  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: {
      sessions: [
        {
          session_id: LATER,
          aspsp_name: "Testbank",
          aspsp_country: "NL",
          psu_type: "business",
          source: "enable_banking",
          valid_until: "2027-06-01",
          can_disconnect: true,
          accounts: [{ uid: "uid-2", name: "J J DE VRIES", iban: "NL02BANK0000000002" }],
        },
        {
          session_id: SOONEST,
          aspsp_name: "Testbank",
          aspsp_country: "NL",
          psu_type: "personal",
          source: "enable_banking",
          valid_until: "2026-09-20",
          can_disconnect: true,
          accounts: [{ uid: "uid-1", name: "J J DE VRIES", iban: "NL01BANK0000000001" }],
        },
      ],
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSyncSessions>);
});

async function clickRenew(user: ReturnType<typeof userEvent.setup>) {
  const menus = await screen.findAllByRole("button", {
    name: /options for this account|opties voor deze rekening/i,
  });
  await user.click(menus[0]!);
  const renew = await screen.findByRole("button", {
    name: /refresh link|restore link|link vernieuwen|link herstellen/i,
  });
  await user.click(renew);
}

function renderPanel() {
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

describe("renewing a bank link from the accounts panel", () => {
  it("starts the renewal for the bank the reader already has", async () => {
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    await waitFor(() => expect(startBankReconnect).toHaveBeenCalledTimes(1));
    expect(startBankReconnect).toHaveBeenCalledWith(
      expect.objectContaining({ aspspName: "Testbank", aspspCountry: "NL" }),
    );
  });

  it("renews the consent that expires first, with its own PSU type", async () => {
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    // `business` here would mean it took whichever session came first in the list rather than the
    // one that ends access soonest — a plausible bug that still renews something.
    await waitFor(() => expect(startBankReconnect).toHaveBeenCalledTimes(1));
    expect(startBankReconnect).toHaveBeenCalledWith(
      expect.objectContaining({ psuType: "personal" }),
    );
  });

  it("says so when the provider refuses, instead of only opening a dialog", async () => {
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "outdated",
      error: new Error("redirect url outdated"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    // The sentence for a stale redirect URL, and it is the one refusal a reader can act on:
    // it names the port, the screen and what to do there. Matched on the part that carries the
    // instruction rather than on the whole paragraph, which is two sentences long in every locale.
    expect(
      await screen.findByText(/Enable Banking redirect URL|Enable Banking-redirect-URL/i),
    ).toBeInTheDocument();
  });

  it("draws the request id of a refusal inside its block (#2071)", async () => {
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "failed",
      error: new ApiError(500, "Internal server error.", undefined, "reqrenew1"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    const sentence = await screen.findByText(en.connectBank.startFailed);
    expect(within(sentence.parentElement!).getByText("reqrenew1")).toBeVisible();
    expect(sentence.textContent).not.toContain("reqrenew1");
  });
});

/* A REFUSED RENEWAL SAYS WHY, AND THE PICKER STAYS SHUT (#2050). The panel showed one sentence and
   then opened the bank picker over it: a blurred modal, so the sentence could not be read, and the
   provider's own words and the help section the phone shows were never drawn. Now the sentence
   stands with the reason and the help link under it, and **Link account** at the foot of the panel
   is the way to pick a bank by hand. */
describe("a refused renewal in the accounts panel", () => {
  const pickerOpen = () => screen.queryByText(en.connectBank.subtitle);

  it("shows the provider's reason and its help section, and does not open the picker", async () => {
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "failed",
      error: new ApiError(502, "ASPSP not found: Testbank", "sync.provider_error"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    expect(await screen.findByText(en.connectBank.startFailed)).toBeInTheDocument();
    expect(screen.getByText("ASPSP not found: Testbank")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "What this means" })).toHaveAttribute(
      "href",
      "/help?p=errors#sync-provider-error",
    );
    expect(pickerOpen()).toBeNull();
  });

  it("links a stale redirect URL to its own section, without the picker", async () => {
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "outdated",
      error: new ApiError(400, "Redirect URL not allowed", "sync.redirect_url_outdated"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    expect(await screen.findByText(en.connectBank.redirectOutdated)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "What this means" })).toHaveAttribute(
      "href",
      "/help?p=errors#sync-redirect-url-outdated",
    );
    expect(pickerOpen()).toBeNull();
  });

  it("says only the sentence when the failure carries no reason and no section", async () => {
    startBankReconnect.mockResolvedValue({
      ok: false,
      reason: "failed",
      error: new Error("popup blocked"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);

    expect(await screen.findByText(en.connectBank.startFailed)).toBeInTheDocument();
    expect(screen.queryByText("popup blocked")).toBeNull();
    expect(screen.queryByRole("link", { name: "What this means" })).toBeNull();
    expect(pickerOpen()).toBeNull();
  });

  it("clears the sentence and the reason when the next attempt starts", async () => {
    startBankReconnect.mockResolvedValueOnce({
      ok: false,
      reason: "failed",
      error: new ApiError(502, "ASPSP not found: Testbank", "sync.provider_error"),
    });
    const user = userEvent.setup();
    renderPanel();
    await clickRenew(user);
    expect(await screen.findByText("ASPSP not found: Testbank")).toBeInTheDocument();

    await clickRenew(user);
    await waitFor(() => expect(startBankReconnect).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(en.connectBank.startFailed)).toBeNull());
    expect(screen.queryByText("ASPSP not found: Testbank")).toBeNull();
  });

  describe("beside a local account no link stands behind", () => {
    beforeEach(() => {
      const served = vi.mocked(useApi.useSyncSessions).getMockImplementation();
      const sessions = (served?.() as { data: { sessions: object[] } }).data.sessions;
      vi.mocked(useApi.useSyncSessions).mockReturnValue({
        data: {
          sessions: [
            ...sessions,
            {
              session_id: "db-only:acc-9",
              aspsp_name: null,
              aspsp_country: null,
              source: "database_only",
              valid_until: null,
              reconnect_required: true,
              can_disconnect: false,
              accounts: [{ uid: "acc-9", account_id: "acc-9", name: "Spaarrekening", iban: null }],
            },
          ],
        },
        isLoading: false,
      } as unknown as ReturnType<typeof useApi.useSyncSessions>);
    });

    it("still opens the picker from Restore on the local account's card", async () => {
      const user = userEvent.setup();
      renderPanel();
      await user.click(await screen.findByRole("button", { name: /^restore$/i }));

      expect(await screen.findByText(en.connectBank.subtitle)).toBeInTheDocument();
      expect(startBankReconnect).not.toHaveBeenCalled();
    });

    it("drops an earlier refusal when Restore opens the picker instead", async () => {
      startBankReconnect.mockResolvedValue({
        ok: false,
        reason: "failed",
        error: new ApiError(502, "ASPSP not found: Testbank", "sync.provider_error"),
      });
      const user = userEvent.setup();
      renderPanel();
      await user.click(await screen.findByRole("button", { name: /^refresh all$/i }));
      expect(await screen.findByText("ASPSP not found: Testbank")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: /^restore$/i }));

      expect(await screen.findByText(en.connectBank.subtitle)).toBeInTheDocument();
      expect(screen.queryByText(en.connectBank.startFailed)).toBeNull();
      expect(screen.queryByText("ASPSP not found: Testbank")).toBeNull();
    });
  });
});
