/**
 * A deleted synced account comes back, and the dialog says so before you press it (#486).
 *
 * `accounts.py:386` sets `is_active = False` when a synced account is deleted and `GET /accounts`
 * filters on that flag, so the account disappears from every screen. It is not gone: the next sync
 * upserts it with `existing.is_active = True` (`sync_service.py:433`).
 *
 * Between those two moments the account is invisible with no screen that lists it, no screen that
 * restores it, and nothing saying it will return. The reader is told "deleted" and sees deleted;
 * that the app quietly disagrees is worse than either outcome on its own.
 *
 * THE ISSUE OFFERED TWO REPAIRS and this is the second: say it in words at the moment the choice is
 * made. The first — a screen listing deleted accounts to restore from — is a new surface, and a new
 * surface is a design question. Saying the truth is not.
 *
 * WHAT MADE IT WORSE THAN SILENCE: the dialog did not merely omit this, it asserted the opposite.
 * "This cannot be undone" is true of a manual account and false of a synced one, so the one line
 * that was there was the wrong one.
 */
import { renderWithI18n as render, screen, waitFor, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead } from "@/lib/types";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_1",
    iban: "NL91ABNA0417164300",
    name: "Betaalrekening",
    balance: 1000,
    balance_source: "provider",
    currency: "EUR",
    is_active: true,
    is_manual: false,
    is_own_account: true,
    manual_account_kind: null,
    account_kind_source: null,
    settlement_iban: null,
    savings_goal: null,
    savings_target_date: null,
    low_balance_threshold: null,
    last_synced: "2026-08-01T10:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...over,
  }) as AccountRead;

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [] }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
    useUpdateAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

// THE COUNT THE DIALOG ASKS FOR NEVER LEAVES THE TEST. Unmocked, `api.transactions.list` fetched
// the page's own origin, which in a run on a box with Balance up is the LIVE :3000: green in CI,
// where nothing listens and the fetch fails at once, and red for an hour on 1 October 2026, when
// the box's backend hung and the fetch outlived `waitFor`. It fails here as it does in CI.
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as typeof import("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...actual.api.transactions,
        list: vi.fn(() => Promise.reject(new Error("no network in this test"))),
      },
    },
  };
});

// The real dialog, not a stub: what is under test is the sentence it shows, and a stubbed confirm
// would let the assertion pass on a dialog that says nothing at all.
import { AccountCard } from "./account-card";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { api } from "@/lib/api";

/* THE SENTENCE MOVED WITH THE BEHAVIOUR (#579). Hiding used to be undone by the next sync, and the
   dialog said so; hiding sticks now, on the reader's own flag, so the dialog says the connection
   keeps syncing and the account stays hidden until it is restored. */
const STAYS_HIDDEN = /stays hidden until you restore it/i;
const RETURNS = /brings this account back/i;
const NO_MORE_FETCHING = /will not fetch new/i;
const FOREVER = /cannot be undone/i;

async function openDelete(acc: AccountRead) {
  // The REAL provider, because the sentence under test is the one the dialog draws. Without it
  // `useConfirm` falls back to a context default that resolves false and renders nothing at all —
  // every assertion would then be about an empty document.
  render(
    <ConfirmProvider>
      <AccountCard account={acc} />
    </ConfirmProvider>,
  );
  // The delete control lives in the card's details drawer, which starts closed — her D3 ruling:
  // the whole row under the head IS the button. Opening it is part of the journey, not setup.
  fireEvent.click(screen.getByRole("button", { name: "Account settings" }));
  // A manual account offers Hide AND Delete since #579; this journey is the destructive one.
  fireEvent.click(screen.getByRole("button", { name: acc.is_manual ? /^Delete$/ : /^Hide$/ }));
  await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("hiding a synced account", () => {
  it("says the account stays hidden until restored, and no longer that the sync brings it back", async () => {
    await openDelete(account({}));
    expect(screen.getByText(STAYS_HIDDEN)).toBeInTheDocument();
    expect(screen.queryByText(RETURNS)).toBeNull();
  });

  it("no longer promises that nothing more will be fetched", async () => {
    // THE ASSERTION THAT CARRIES IT. The dialog did not merely omit the truth — it said "Balance
    // will not fetch new ones for this account after this", which the bank connection contradicts
    // on its very next run. A sentence that is wrong is worse than one that is missing.
    await openDelete(account({}));
    expect(screen.queryByText(NO_MORE_FETCHING)).toBeNull();
  });

  it("names the way back", async () => {
    // A caveat with no way out is half a message: the section that lists what was hidden is
    // named, because that is where the account is restored from.
    await openDelete(account({}));
    expect(screen.getByText(/under Hidden accounts/i)).toBeInTheDocument();
  });
});

describe("deleting a manual account", () => {
  it("still says it cannot be undone, because there it is true", async () => {
    // Nothing syncs a manual account, so deleting one really is the end of it — a hard delete with
    // its transactions cascading away. The two dialogs must not drift into each other.
    await openDelete(account({ id: "acc_m", is_manual: true, manual_account_kind: "savings" }));
    expect(screen.getByText(FOREVER)).toBeInTheDocument();
    expect(screen.queryByText(RETURNS)).toBeNull();
  });

  it("offers Hide beside Delete, and Hide says nothing is deleted (#579)", async () => {
    render(
      <ConfirmProvider>
        <AccountCard
          account={account({ id: "acc_m", is_manual: true, manual_account_kind: "savings" })}
        />
      </ConfirmProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Account settings" }));
    fireEvent.click(screen.getByRole("button", { name: /^Hide$/ }));
    await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
    expect(screen.getByText(STAYS_HIDDEN)).toBeInTheDocument();
    expect(screen.queryByText(FOREVER)).toBeNull();
  });

  it("counts every row the delete takes along: the transfers and the hidden rows too", async () => {
    // 1,000 rows listed with the transfers and 482 hidden ones: the delete erases all 1,482, and the
    // plain list (transfers left out, hidden rows left out) said fewer.
    const answer = async (filter?: { merged_only?: boolean }) => ({
      items: [],
      total: filter?.merged_only ? 482 : 1000,
      page: 1,
      page_size: 1,
      pages: 1,
    });
    // Once per read, so the file's own refusal stands for every other case.
    vi.mocked(api.transactions.list).mockImplementationOnce(answer).mockImplementationOnce(answer);
    await openDelete(account({ id: "acc_m", is_manual: true, manual_account_kind: "savings" }));

    expect(screen.getByRole("dialog")).toHaveTextContent("1,482 transactions go with it.");
    expect(api.transactions.list).toHaveBeenCalledWith({
      account_ids: ["acc_m"],
      merged_only: true,
      exclude_internal: false,
      page_size: 1,
    });
  });
});
