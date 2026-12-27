import { test, expect, type APIRequestContext, type Page } from "@playwright/test";

import { csrfHeaders, rowsOf } from "./helpers/ledger";
import { E2E_USERNAME } from "./helpers/session";

/**
 * A BANK LINKED END TO END, AGAINST A MOCK BANK (#1949). `enable-banking-consent.spec.ts` stops at
 * the redirect to the bank, with both calls stubbed in the browser; the backend tested the callback
 * on its own. Nothing walked the whole way: the bank chosen, the consent given at the bank, the
 * callback with its `code` and `state`, the session stored, the account on the screen, and the first
 * sync with its bookings and balance.
 *
 * THE BANK IS `scripts/e2e_mock_bank.py`, on loopback, which `scripts/e2e_local.sh` and the CI job
 * start beside the stack. The backend's client is the real one: only its base URL points at the
 * mock, it signs every call with the stack's key, and the mock refuses a call whose signature does
 * not hold. Every session the mock makes holds an account of its own, so a retry links a fresh one.
 *
 * IT RUNS AFTER EVERY OTHER SPEC, in the `reconfirm` project (`playwright.config.ts`): a synced
 * account is a LINKED one, every screen that counts linked accounts counts it, and Insights asserts
 * on a ledger without one. `afterAll` disconnects the session (at the mock too) and hides the
 * account: deleting a synced account only hides it.
 */

/** What the mock bank states (`scripts/e2e_mock_bank.py`): its name, the balance and the bookings. */
const BANK = "Balance Mock Bank";
const BALANCE = /€\s?1,234\.56/;
const BOOKINGS = [
  { party: "Harbour Grocer", amount: -52.4 },
  { party: "Lantern Streaming", amount: -19.99 },
  { party: "Meadow Payroll", amount: 2500 },
];

interface LinkedSession {
  session_id: string;
  aspsp_name: string | null;
  source: string;
  accounts: { uid: string; name: string | null; iban: string | null }[];
}

interface StoredAccount {
  id: string;
  iban: string | null;
  name: string;
  balance: number;
  is_manual: boolean;
  last_synced: string | null;
}

/** The mock bank's sessions as the panel reads them: `GET /sync/list-sessions`, the database. */
async function bankSessions(request: APIRequestContext): Promise<LinkedSession[]> {
  const res = await request.get("/api/v1/sync/list-sessions");
  expect(res.ok(), `sessions: ${res.status()} ${await res.text()}`).toBeTruthy();
  const { sessions } = (await res.json()) as { sessions: LinkedSession[] };
  return sessions.filter((s) => s.aspsp_name === BANK && s.source === "session");
}

async function storedAccounts(request: APIRequestContext): Promise<StoredAccount[]> {
  const res = await request.get("/api/v1/accounts");
  expect(res.ok(), `accounts: ${res.status()} ${await res.text()}`).toBeTruthy();
  return (await res.json()) as StoredAccount[];
}

/**
 * The accounts as the NEXT page load will paint them: the query cache the app persists to
 * `localStorage` (`balance-rq-cache`, `components/providers.tsx`) and restores on a full load. A
 * restored `["accounts"]` younger than its two-minute `staleTime` is not fetched again, so a page
 * that loads before this holds the synced account paints the list from before the sync.
 */
async function persistedAccounts(page: Page): Promise<StoredAccount[]> {
  return page.evaluate(() => {
    const raw = window.localStorage.getItem("balance-rq-cache");
    if (!raw) return [];
    const { clientState } = JSON.parse(raw) as {
      clientState?: { queries?: { queryHash: string; state: { data?: unknown } }[] };
    };
    const query = clientState?.queries?.find((q) => q.queryHash === '["accounts"]');
    return Array.isArray(query?.state.data) ? (query.state.data as StoredAccount[]) : [];
  });
}

/** The accounts panel, reached the way a reader reaches it: the user menu on the dashboard. */
async function openAccountsPanel(page: Page) {
  await page.goto("/");
  await page
    .getByRole("button", { name: new RegExp(`^(${E2E_USERNAME}|account)$`, "i") })
    .first()
    .click();
  await page
    .getByRole("menu", { name: /^account$/i })
    .getByRole("menuitem", { name: /^accounts$/i })
    .click();
  return page.getByRole("dialog", { name: /^accounts$/i });
}

test.afterAll(async ({ request }) => {
  const headers = await csrfHeaders(request);
  for (const session of await bankSessions(request)) {
    const gone = await request.delete(`/api/v1/sync/disconnect/${session.session_id}`, { headers });
    expect(gone.ok(), `disconnect: ${gone.status()} ${await gone.text()}`).toBeTruthy();
  }
  expect(await bankSessions(request), "every session of the bank disconnected").toHaveLength(0);
  // The mock's accounts all stand on its bank code, MOCK: every one a run linked is hidden.
  for (const account of await storedAccounts(request)) {
    if (account.is_manual || !account.iban?.includes("MOCK")) continue;
    const hidden = await request.delete(`/api/v1/accounts/${account.id}`, { headers });
    expect(hidden.ok(), `hide: ${hidden.status()} ${await hidden.text()}`).toBeTruthy();
  }
});

test("a bank linked on its consent page comes back on the callback, and its first sync brings rows and a balance", async ({
  page,
  context,
}) => {
  // The waits below add up to 168 s at most (`npm run e2e:budget`); the run takes 10 to 30 s.
  test.setTimeout(180_000);
  // Nothing leaves the box from the browser either: the panel draws a bank's logo from the
  // provider's site, and this stack is loopback only.
  await context.route(/^https?:\/\/(?!(?:localhost|127\.0\.0\.1)[:/])/, (route) => route.abort());
  const before = new Set((await bankSessions(page.request)).map((s) => s.session_id));

  // 1 · Choose the bank. The list is the mock's, through the backend: nothing stubbed here.
  const panel = await openAccountsPanel(page);
  const linkAccount = panel.getByRole("button", { name: /link account/i });
  await expect(linkAccount).toBeVisible({ timeout: 15_000 });
  const dialog = page.getByRole("dialog", { name: "Link bank" });
  const bank = dialog.getByRole("button", { name: BANK, exact: true });
  // Retried until React has hydrated the button; clicked only while the dialog is not yet open.
  await expect(async () => {
    if (!(await dialog.count())) await linkAccount.click({ timeout: 3000 });
    await expect(bank).toBeVisible({ timeout: 5000 });
  }).toPass({ timeout: 20_000 });
  await bank.click();

  // 2 · Consent at the bank, in the tab the dialog opens. The bank sends that tab back to the
  //     callback with a code and the state; the callback stores the session and lands on
  //     /connected, which tells the dialog and closes the tab.
  const bankTab = page.waitForEvent("popup");
  await dialog.getByRole("button", { name: "Link", exact: true }).click();
  const consent = await bankTab;
  // Listened for BEFORE the click: /connected closes the tab within milliseconds of the click
  // returning, and a `close` that fired before `waitForEvent` was called is never seen.
  const tabClosed = consent.waitForEvent("close", { timeout: 20_000 });
  await consent.getByRole("button", { name: "Allow access" }).click();
  await tabClosed;
  await expect(dialog).toBeHidden({ timeout: 10_000 });

  // 3 · The callback stored the session, and the panel shows its account: never synced yet.
  const fresh = (await bankSessions(page.request)).filter((s) => !before.has(s.session_id));
  expect(fresh, "the callback stored one new session of the bank").toHaveLength(1);
  const linked = fresh[0]!.accounts[0]!;
  expect(linked.iban, "the account the bank delivered with the session").toMatch(
    /^NL\d\dMOCK\d{10}$/,
  );
  const name = linked.name ?? "";
  const row = panel.locator("div.grid", { hasText: name }).filter({ hasText: "never" });
  await expect(row).toBeVisible({ timeout: 10_000 });

  // 4 · The first sync, from "Sync now" under the activity row in the user menu.
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await page.getByRole("button", { name: new RegExp(`^${E2E_USERNAME}`) }).click();
  await page.locator('[role="menu"] [data-menu-group="app"] [role="menuitem"]').first().click();
  const activity = page.locator('[role="menu"] [data-activity-list]');
  await activity.getByRole("button", { name: "Sync now" }).click();
  let accountId = "";
  await expect
    .poll(
      async () => {
        const synced = (await storedAccounts(page.request)).find((a) => a.iban === linked.iban);
        accountId = synced?.id ?? "";
        return synced?.last_synced ? synced.balance : null;
      },
      { timeout: 45_000, message: "the first sync stores the account with the bank's balance" },
    )
    .toBeCloseTo(1234.56, 2);
  // The server has it; the page learns it from its own `sync/status` poll, refetches and persists
  // the accounts (throttled). Steps 5 and 6 are full loads that start from that persisted cache, so
  // they wait for it to hold the synced account, or step 6 paints the list from before the sync.
  await expect
    .poll(
      async () => {
        const cached = (await persistedAccounts(page)).find((a) => a.iban === linked.iban);
        return cached?.last_synced ? cached.balance : null;
      },
      { timeout: 15_000, message: "the page persisted the synced account before it navigates" },
    )
    .toBeCloseTo(1234.56, 2);

  // 5 · Its bookings, as the bank listed them over two pages, each with the bank's sign.
  const amounts = (await rowsOf(page.request, accountId))
    .map((r) => r.amount)
    .sort((a, b) => a - b);
  expect(amounts, "three bookings, no more").toHaveLength(BOOKINGS.length);
  BOOKINGS.forEach((booking, i) => expect(amounts[i]).toBeCloseTo(booking.amount, 2));
  await page.goto(`/transactions?txn_accs=${accountId}`);
  await expect(page.locator("tbody tr").first()).toBeVisible({ timeout: 15_000 });
  for (const booking of BOOKINGS) {
    await expect(page.locator("tbody tr", { hasText: booking.party })).toBeVisible();
  }

  // 6 · And the account on its card with the balance the bank stated.
  const after = await openAccountsPanel(page);
  const card = after.locator("div.group.rounded-card", { hasText: name });
  await expect(card).toBeVisible({ timeout: 10_000 });
  await expect(card).toContainText(BALANCE);
});
