import { test, expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
  hiddenRowsOf,
  rowsOf,
} from "./helpers/ledger";

/**
 * THE DUPLICATES SCREEN, END TO END (#1595). Two bookings of one amount, on one day, with one
 * party, are offered as a possible duplicate. Merge hides the second behind the first, so the pair
 * counts once: in the list, and in the balance the two moved. Put back, under Hidden, undoes it.
 *
 * WHY THE SCAN IS TOLD TO FORGET FIRST. The server keeps its pair scan for ten minutes, and a row
 * typed by hand does not clear it (`endpoints/transactions.py`, the duplicate cache): any spec that
 * opened the transaction list before this one left an answer without these rows. A tag write
 * clears it, and an empty list written on a row that has no tags changes nothing else.
 *
 * WHY THE BALANCE. Both rows are typed by hand on a hand-kept account, so each moved the account's
 * own balance: two payments stand at twice the amount, a merge gives one back, and Put back takes
 * it again. That is the figure in which "counts once" is money rather than a row count.
 */
const PARTY = `Doubleshop ${RUN_TAG}`;
const AMOUNT = -38.9;
const TWICE = -77.8;

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** The account's balance, as the accounts list states it. */
async function balanceOf(request: APIRequestContext, id: string): Promise<number | undefined> {
  const res = await request.get("/api/v1/accounts");
  expect(res.ok(), `accounts: ${res.status()}`).toBeTruthy();
  const accounts = (await res.json()) as { id: string; balance: number }[];
  return accounts.find((account) => account.id === id)?.balance;
}

/** Whether the server's scan offers these rows together, as one group. */
async function offered(request: APIRequestContext, ids: string[]): Promise<boolean> {
  const res = await request.get("/api/v1/transactions/duplicate-suspects");
  expect(res.ok(), `duplicate suspects: ${res.status()}`).toBeTruthy();
  const { groups } = (await res.json()) as { groups: { id: string }[][] };
  return groups.some((group) => ids.every((id) => group.some((txn) => txn.id === id)));
}

/** The innermost block in `scope` holding the party's name and the named button: a card's head. */
function headWith(page: Page, scope: Locator, button: string): Locator {
  const name = page.getByText(PARTY, { exact: true });
  const control = page.getByRole("button", { name: button, exact: true });
  return scope.locator("div").filter({ has: name }).filter({ has: control }).last();
}

test("a merged pair counts once, and Put back brings the second back", async ({ page }) => {
  test.setTimeout(120_000);
  const headers = await csrfHeaders(page.request);
  const id = await createManualAccount(page.request, headers, {
    iban: `E2EDOUBLE${RUN_TAG.toUpperCase()}`,
    name: `E2E duplicates ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  const booking = { account_id: id, amount: AMOUNT, counterparty_name: PARTY };
  const first = await addManualRow(page.request, headers, booking);
  const second = await addManualRow(page.request, headers, booking);
  const pair = [first, second];
  const forget = await page.request.patch(`/api/v1/transactions/${first}`, {
    headers,
    data: { tags: [] },
  });
  expect(forget.ok(), `tag write: ${forget.status()} ${await forget.text()}`).toBeTruthy();
  await expect.poll(() => offered(page.request, pair), { timeout: 10_000 }).toBe(true);
  expect(await balanceOf(page.request, id)).toBeCloseTo(TWICE, 2);

  await page.goto(`/transactions?txn_accs=${id}`);
  const opener = page.getByRole("button", { name: "Possible duplicate transactions" });
  await expect(opener).toBeVisible({ timeout: 15_000 });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Possible duplicate transactions" });
  const offer = headWith(page, dialog, "Merge");
  await expect(offer).toBeVisible({ timeout: 10_000 });
  await offer.getByRole("button", { name: "Merge", exact: true }).click();

  // Off the offer; on the server one row stands, the other behind it, and the balance holds one.
  await expect(offer).toHaveCount(0, { timeout: 10_000 });
  const standing = async () => (await rowsOf(page.request, id)).map((txn) => txn.id);
  await expect.poll(async () => (await standing()).length, { timeout: 10_000 }).toBe(1);
  const [kept] = await standing();
  expect(pair).toContain(kept);
  const behind = (await hiddenRowsOf(page.request, id)).map((txn) => txn.duplicate_of_id);
  expect(behind, "the other row stands behind the one kept").toEqual([kept]);
  expect(await balanceOf(page.request, id)).toBeCloseTo(AMOUNT, 2);
  // Polled, not read once: the server drops its suspects cache before the merge commits, so a read
  // in that window can hand back the old list for a moment (a server-side order, reported).
  await expect
    .poll(() => offered(page.request, pair), {
      message: "a merged pair is not offered again",
      timeout: 10_000,
    })
    .toBe(false);

  // Under Hidden, as the server lists it, and put back.
  await dialog.getByRole("button", { name: /^Hidden/ }).click();
  const merged = headWith(page, dialog, "Put back");
  await expect(merged).toContainText("merged on", { timeout: 10_000 });
  await merged.getByRole("button", { name: "Put back", exact: true }).click();
  await expect.poll(async () => (await standing()).length, { timeout: 10_000 }).toBe(2);
  expect(await hiddenRowsOf(page.request, id)).toEqual([]);
  expect(await balanceOf(page.request, id)).toBeCloseTo(TWICE, 2);
  await expect.poll(() => offered(page.request, pair), { timeout: 10_000 }).toBe(true);
});
