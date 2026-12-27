/**
 * Her two places in the accounts panel: the head, and the row that carried three things.
 *
 * THE TOTAL sat in a sunk box with a rounded corner and a wallet glyph — the same shape as the
 * account cards under it — so the largest figure in the panel read as one of them instead of as
 * their sum. It stands on the panel ground now, in the head grammar the app already has.
 *
 * BANK LINKS had a caps label, a restore-all button and a link-account button on one row, and the
 * how-to about one account per consent shouting in ochre across the full width. The heading takes
 * its own line with a count; the sentence moves into a block at its own button, where only the
 * HEAD is ochre because that is the state; and linking a bank goes under the cards, where the next
 * bank will stand.
 *
 * Seeded with a consent the bank no longer links (`database_only`), because that is the only state
 * in which the expired block exists at all.
 *
 * MEASURED RED, EACH FOR ITS OWN REASON, against the panel as it was — in a worktree on the commit
 * before this change, with the panel fully rendered rather than absent:
 *
 *   1  the joined label does not exist          (the head said "Total balance" and "Accounts (3)")
 *   2  `num tabular text-[30px] …` ≠ 40px       (the figure was there, in the box, at 30)
 *   3  a button shares the heading's row        (two of them did)
 *   4  "3 links have expired" does not exist    (the sentence was loose, in ochre, full width)
 *   5  the link-account control is not dashed   (it was a bordered pill in the heading row)
 *   6  no button is named exactly "Restore"     (it was "Restore link", in ochre)
 *
 * The first version of this file mounted `<AccountsPanel />` without `open`. The panel then
 * renders NOTHING, all six fail on an empty document, and six failures for one reason were read as
 * six measurements. Red is not evidence; red for the stated reason is.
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

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const IBANS = ["NL01BANK0000000001", "NL02BANK0000000002", "NL03BANK0000000003"];

beforeEach(() => {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: IBANS.map((iban, i) => ({
      id: `acc-${i}`,
      name: `Account ${i + 1}`,
      is_manual: false,
      is_active: true,
      currency: "EUR",
      balance: 1000,
      iban,
    })),
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  // The panel prints the totals the server summed in the base (#1850).
  vi.mocked(useApi.useAccountsSummary).mockReturnValue({
    data: {
      base_currency: "EUR",
      count: 3,
      total_base: 3000,
      groups: [{ group: "linked", count: 3, total_base: 3000 }],
      converted: false,
      unconvertible_currencies: [],
    },
  } as unknown as ReturnType<typeof useApi.useAccountsSummary>);

  // The state that makes the block exist: accounts no link stands behind any more.
  serveSessions(IBANS.map((iban, i) => unlinked(`acc-${i}`, iban)));
});

/** One `database_only` item per account, the shape `list_sessions` serves them in. */
function unlinked(accountId: string, iban: string) {
  return {
    session_id: `db-only:${accountId}`,
    aspsp_name: null,
    aspsp_country: null,
    source: "database_only",
    valid_until: null,
    reconnect_required: true,
    no_accounts_from_bank: false,
    can_disconnect: false,
    accounts: [{ uid: accountId, account_id: accountId, name: "J J DE VRIES", iban }],
  };
}

function serveSessions(sessions: object[]) {
  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: { sessions },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSyncSessions>);
}

function mount() {
  // `open` IS REQUIRED. Without it the panel renders nothing at all, and every assertion below
  // fails for that reason instead of the one it is about — which is how this file was first
  // written and mistaken for a valid red measurement.
  return renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

describe("the panel head", () => {
  it("says what the figure is and how many it counts, in one line", () => {
    mount();
    expect(screen.getByText(/Total balance · 3 accounts/i)).toBeInTheDocument();
  });

  it("stands the figure on the panel ground rather than in a box", () => {
    mount();
    // FOUND BY THE AMOUNT, not by the label, so this fails on its own terms rather than on the
    // same missing text as the assertion above: on the panel as it was, this figure exists and
    // sits in the sunk box with the wallet glyph beside it.
    // The same amount appears again as the bank group's subtotal further down, so take the FIRST
    // in document order — the head is rendered before the groups. Not selected by the class this
    // test is about, which would make the assertion circular.
    const figure = screen.getAllByText("€3,000.00")[0]!;
    expect(figure.className).toContain("num");
    expect(figure.className).toContain("text-[40px]");
    const block = figure.parentElement!;
    expect(
      block.className,
      "the sunk card ground is what made it read as an account",
    ).not.toContain("bg-bg-elevated");
    expect(block.querySelector("svg"), "and the wallet glyph with it").toBeNull();
  });
});

describe("the bank-links section", () => {
  it("gives the heading its own row, with a count and no controls", () => {
    mount();
    const heading = screen.getByText(/^Bank links$/i);
    const row = heading.parentElement!;
    expect(row.querySelector("button"), "no control shares the heading's row").toBeNull();
    expect(row.textContent).toMatch(/1 bank · 3 accounts/i);
  });

  it("puts the how-to in the block with its own button, in ordinary ink", () => {
    mount();
    const head = screen.getByText(/^3 accounts have lost their bank link$/);
    expect(head.className).toContain("text-warn");
    const sentence = screen.getByText(/only allow selecting one account per consent/i);
    // The instruction is not the state: ochre is reserved for the head above it.
    expect(sentence.className).not.toContain("text-warn");
    const action = screen.getByRole("button", { name: /^restore all 3$/i });
    expect(action.className, "the panel's one filled action").toContain("bg-warn");
  });
});

/* THE HEADING SAYS WHAT THE NUMBER COUNTS (#2050). `list_sessions` serves one `database_only`
   item per account no link stands behind, and the counter adds up their accounts, so three stopped
   accounts read 3. The heading said "3 links have expired" over it, and the help said the number
   counted links. A card whose link still exists but wants a fresh login is not counted. */
describe("the restore counter", () => {
  it("names one account in the singular", () => {
    serveSessions([unlinked("acc-0", IBANS[0]!)]);
    mount();
    expect(screen.getByText(/^1 account has lost its bank link$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^restore all 1$/i })).toBeInTheDocument();
  });

  it("counts only the accounts with no link left, not a link that wants a fresh login", () => {
    serveSessions([
      unlinked("acc-0", IBANS[0]!),
      {
        session_id: "sess-relogin",
        aspsp_name: "Testbank",
        aspsp_country: "NL",
        source: "enable_banking",
        valid_until: "2027-01-01",
        reconnect_required: true,
        can_disconnect: true,
        accounts: [{ uid: "uid-1", name: "J J DE VRIES", iban: IBANS[1] }],
      },
      {
        session_id: "sess-empty",
        aspsp_name: "Otherbank",
        aspsp_country: "NL",
        source: "enable_banking",
        valid_until: "2027-01-01",
        no_accounts_from_bank: true,
        can_disconnect: true,
        accounts: [],
      },
    ]);
    mount();
    expect(screen.getByText(/^1 account has lost its bank link$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^restore all 1$/i })).toBeInTheDocument();
  });

  it("offers linking a bank under the cards, not in the heading", () => {
    mount();
    const link = screen.getByRole("button", { name: /link account/i });
    expect(link.className).toContain("border-dashed");
    expect(link.className).toContain("w-full");
  });

  it("leaves the per-bank control grey, so one action is heavier than the other", () => {
    mount();
    const restore = screen.getByRole("button", { name: /^restore$/i });
    expect(restore.className).not.toContain("border-warn");
    expect(restore.className).toContain("border-border-strong");
  });
});
