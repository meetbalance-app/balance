/**
 * Unlink revokes the WHOLE consent, so the dialog names every account under it (#474).
 *
 * The account-level unlink has had a confirmation since B2. The session-level one — the
 * destructive half — had none: the button called `onDisconnect(sessionId)` straight from the row
 * menu. And the row menu belongs to ONE account, so a reader reasonably takes the action for that
 * account while it ends access for every account under the authorisation. Nothing on screen named
 * the others, so they could not learn what they had lost and could not find the way back either.
 *
 * NO DANGER LINE IS ASSERTED HERE ON PURPOSE. `account-card.tsx` carries the ruling in its own
 * words: unlinking a bank account is a soft delete, access goes and the data stays, so red would
 * be a warning about something that does not happen. The dialog says the transactions stay.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";

import { within } from "@testing-library/react";

import { renderWithI18n, screen, waitFor } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { readInAmsterdamSummer } from "@/test/reader-clock";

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

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const SESSION_ID = "sess-9f2c1a44";
/**
 * THE WORST REALISTIC SEED, not the friendliest.
 *
 * Three accounts under ONE authorisation — the defect is invisible with one — and the bank returns
 * the ACCOUNT HOLDER for all three, so the mandate names are identical. The names the reader knows
 * live on the stored accounts and are matched by IBAN. A dialog that listed what the bank sent
 * would read "J J DE VRIES, J J DE VRIES, J J DE VRIES", which names nothing; a seed where the two
 * happen to agree could not tell the two apart.
 */
const HOLDER = "J J DE VRIES";
const IBANS = ["NL01BANK0000000001", "NL02BANK0000000002", "NL03BANK0000000003"];
const NAMES = ["Betaalrekening", "Spaarrekening", "Zakelijk"];

const disconnect = vi.fn();

beforeEach(() => {
  disconnect.mockClear();

  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: NAMES.map((name, i) => ({
      id: `acc-${i}`,
      name,
      is_manual: false,
      is_active: true,
      currency: "EUR",
      balance: 100,
      iban: IBANS[i],
    })),
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);

  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: {
      sessions: [
        {
          session_id: SESSION_ID,
          aspsp_name: "Testbank",
          aspsp_country: "NL",
          source: "enable_banking",
          valid_until: "2027-01-01",
          can_disconnect: true,
          accounts: IBANS.map((iban, i) => ({
            uid: `uid-${i}`,
            name: HOLDER,
            iban,
          })),
        },
      ],
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSyncSessions>);

  vi.mocked(useApi.useDisconnectSession).mockReturnValue({
    mutate: disconnect,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useDisconnectSession>);
});

async function openUnlink(user: ReturnType<typeof userEvent.setup>) {
  const menus = await screen.findAllByRole("button", {
    name: /options for this account|opties voor deze rekening/i,
  });
  expect(menus.length, "the seeded consent must render one row menu per account").toBe(3);
  await user.click(menus[0]!);
  const unlink = await screen.findByRole("button", { name: /^(ontkoppelen|unlink)$/i });
  await user.click(unlink);
}

describe("unlinking a bank connection from a row menu", () => {
  it("asks first, names every account under the consent, and only then disconnects", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );

    await openUnlink(user);

    // THE ASK ITSELF. Without it the click below has already revoked the authorisation.
    // ANCHORED ON THE CONFIRM DIALOG'S OWN TITLE, not on `role="dialog"`: the side panel this
    // renders inside is a dialog too, so a bare role query finds the panel and would keep finding
    // it after the confirmation was deleted again.
    const dialog = await screen.findByRole("dialog", {
      name: /unlink this bank connection|deze bankkoppeling ontkoppelen/i,
    });
    expect(
      disconnect,
      "onDisconnect must not run before the reader has confirmed",
    ).not.toHaveBeenCalled();

    // EVERY account under the consent, by the name THE READER gave it — not just the row that was
    // clicked, and not the account holder the bank sends back for all three.
    for (const name of NAMES) {
      expect(
        dialog.textContent,
        `the dialog must name "${name}", which loses access too`,
      ).toContain(name);
    }
    expect(
      dialog.textContent,
      "the mandate name is the same on all three accounts, so it names none of them",
    ).not.toContain(HOLDER);

    const confirmButton = within(dialog).getByRole("button", {
      name: /koppeling weghalen|remove connection/i,
    });
    await user.click(confirmButton);

    await waitFor(() => expect(disconnect).toHaveBeenCalledWith(SESSION_ID));
  });

  it("cancelling leaves the connection alone", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );

    await openUnlink(user);

    const dialog = await screen.findByRole("dialog", {
      name: /unlink this bank connection|deze bankkoppeling ontkoppelen/i,
    });
    await user.click(within(dialog).getByRole("button", { name: /annuleren|cancel/i }));

    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", {
          name: /unlink this bank connection|deze bankkoppeling ontkoppelen/i,
        }),
      ).toBeNull(),
    );
    expect(disconnect, "a cancelled dialog must revoke nothing").not.toHaveBeenCalled();
  });
});

describe("the result of a reload", () => {
  /**
   * The panel set the message and closed itself in the same handler (#472). `successMsg` renders
   * INSIDE the `{open && …}` block, so the sentence that was just written was unmounted in the
   * same tick — a result nobody could read, on the one action that takes minutes.
   *
   * THE ERROR PATH IS ASSERTED TOO. It never closed the panel, so it looked fine; but a test that
   * only covered success would go green on a repair that closed the panel on failure instead.
   */
  function reloadResolving(outcome: "ok" | "fail") {
    vi.mocked(useApi.useForceResync).mockReturnValue({
      mutate: (_vars: unknown, opts: { onSuccess?: (d: unknown) => void; onError?: () => void }) =>
        outcome === "ok" ? opts.onSuccess?.({ inserted: 7 }) : opts.onError?.(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useForceResync>);
  }

  async function reload(user: ReturnType<typeof userEvent.setup>) {
    const menus = await screen.findAllByRole("button", {
      name: /options for this account|opties voor deze rekening/i,
    });
    await user.click(menus[0]!);
    await user.click(await screen.findByRole("button", { name: /^reload transactions$/i }));
    await user.click(await screen.findByRole("button", { name: /^reload$/i }));
  }

  it("leaves the message on screen after the reload succeeds", async () => {
    reloadResolving("ok");
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reload(user);

    await waitFor(() => expect(screen.getByText(/reload complete/i)).toBeInTheDocument());
    // The panel itself has to still be there, or the assertion above could pass on a message that
    // moved somewhere else while the section the reader was working in vanished.
    expect(screen.getByRole("button", { name: /^reload$/i })).toBeInTheDocument();
  });

  it("says complete without claiming a number it did not measure", async () => {
    // `{count}` was `data.inserted`, which counts every row merged — new or unchanged. Seven rows
    // touched and none of them new read "Reload complete (7 new)".
    reloadResolving("ok");
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reload(user);

    // ON THE MESSAGE ELEMENT, not on the document: `queryByText(/7/)` matched "until 1 Jan 2027"
    // in the consent line and failed on a screen that was already correct.
    const msg = await screen.findByText(/reload complete/i);
    expect(msg.textContent).not.toMatch(/\d/);
  });

  it("leaves the message on screen after the reload fails", async () => {
    reloadResolving("fail");
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reload(user);

    await waitFor(() => expect(screen.getByText(/reload failed/i)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /^reload$/i })).toBeInTheDocument();
  });

  it("draws the request id of a failed reload under its sentence (#2071)", async () => {
    vi.mocked(useApi.useForceResync).mockReturnValue({
      mutate: (_vars: unknown, opts: { onError?: (error: unknown) => void }) =>
        opts.onError?.(new ApiError(500, "Internal server error.", undefined, "reqreload1")),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useForceResync>);
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reload(user);

    const sentence = await screen.findByText(/reload failed/i);
    expect(within(sentence.parentElement!).getByText("reqreload1")).toBeVisible();
    expect(sentence.textContent).not.toContain("reqreload1");
  });

  it("drops the id with its sentence when the menu opens the reload again (#2071)", async () => {
    // The row menu's reload item clears the sentence; an id left behind would stand there with a
    // Copy button and no error above it.
    vi.mocked(useApi.useForceResync).mockReturnValue({
      mutate: (_vars: unknown, opts: { onError?: (error: unknown) => void }) =>
        opts.onError?.(new ApiError(500, "Internal server error.", undefined, "reqreload1")),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useForceResync>);
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reload(user);
    expect(await screen.findByText("reqreload1")).toBeVisible();

    const menus = await screen.findAllByRole("button", {
      name: /options for this account|opties voor deze rekening/i,
    });
    await user.click(menus[0]!);
    await user.click(await screen.findByRole("button", { name: /^reload transactions$/i }));

    await waitFor(() => expect(screen.queryByText(/reload failed/i)).toBeNull());
    expect(screen.getByRole("button", { name: /^reload$/i })).toBeInTheDocument();
    expect(screen.queryByText("reqreload1")).toBeNull();
  });
});

/**
 * A RESET THAT DELETED NOTHING SAYS SO (#2148). The server answers `cleared: false` when the bank's
 * listing could not say which stored rows it replaces (a row without an id); the panel said "Reload
 * complete" whatever came back, a sentence that reads as the reset having done what it promised.
 */
describe("the result of a full reset", () => {
  function resetAnswering(answer: { cleared: boolean; deleted: number }) {
    vi.mocked(useApi.useForceResync).mockReturnValue({
      mutate: (_vars: unknown, opts: { onSuccess?: (d: unknown) => void }) =>
        opts.onSuccess?.({ ...answer, inserted: 2 }),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useForceResync>);
  }

  async function reset(user: ReturnType<typeof userEvent.setup>) {
    const menus = await screen.findAllByRole("button", {
      name: /options for this account|opties voor deze rekening/i,
    });
    await user.click(menus[0]!);
    await user.click(await screen.findByRole("button", { name: /^reload transactions$/i }));
    await user.click(await screen.findByRole("button", { name: /^full reset \+ reload$/i }));
    await user.click(await screen.findByRole("button", { name: /^yes, reset and reload$/i }));
  }

  it("says nothing was deleted when the server answers not cleared", async () => {
    resetAnswering({ cleared: false, deleted: 0 });
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reset(user);

    const msg = await screen.findByText(/nothing was deleted/i);
    expect(msg).toHaveClass("text-warn");
    expect(screen.queryByText(/reload complete/i)).toBeNull();
  });

  it("says complete when the reset deleted what the bank sends again", async () => {
    resetAnswering({ cleared: true, deleted: 3 });
    const user = userEvent.setup();
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );
    await reset(user);

    expect(await screen.findByText(/reload complete/i)).toHaveClass("text-income");
    expect(screen.queryByText(/nothing was deleted/i)).toBeNull();
  });
});

/**
 * THE DATE OF THE LAST SYNC IS THE READER'S DAY (#1534). `last_synced` arrives naive UTC, and the
 * row printed its first ten characters: the UTC day. 22:30 UTC on 24 September is 00:30 on the
 * 25th in Amsterdam, and until two in the morning the row said the 24th.
 */
describe("the date of the last sync", () => {
  let undoClock: () => void = () => undefined;
  afterEach(() => {
    undoClock();
    undoClock = () => undefined;
  });

  it("is the local day of the stamp, not its UTC day", async () => {
    undoClock = readInAmsterdamSummer();
    vi.mocked(useApi.useAccounts).mockReturnValue({
      data: NAMES.map((name, i) => ({
        id: `acc-${i}`,
        name,
        is_manual: false,
        is_active: true,
        currency: "EUR",
        balance: 100,
        iban: IBANS[i],
        // Naive UTC, as the API sends it; only the first account has ever synced.
        last_synced: i === 0 ? "2026-09-24T22:30:00" : null,
      })),
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAccounts>);
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );

    expect(await screen.findByText(formatDate("2026-09-25"))).toBeInTheDocument();
    expect(screen.queryByText(formatDate("2026-09-24"))).toBeNull();
  });
});
