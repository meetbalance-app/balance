import { test, expect, type APIRequestContext } from "@playwright/test";

import { RUN_TAG, createManualAccount, csrfHeaders, deleteAccount } from "./helpers/ledger";
import { AVATAR_NAME } from "./helpers/session";

/**
 * A LOAN KEPT BY HAND, END TO END (#1381, #1021). A hand-kept account of the loan kind holds what
 * is owed as a negative balance; the API refuses a positive one (#1332). The accounts panel has to
 * show it as money owed with its kind chosen, and net worth has to go DOWN by it: the one
 * direction a sign error would turn around.
 *
 * WHY NINE MILLION. Net worth is one figure for the whole shared database, and the specs running
 * beside this one move it while it is read: the report chain alone books a seven-digit purchase
 * and deletes it again. A loan no neighbour can mask makes the direction unmistakable, so the
 * assertion is a bound (down by more than five million) rather than an exact difference another
 * spec would break; a sign error lands at plus nine million, nowhere near it. The loan kind leaves
 * budget money alone, so no board another spec measures sees it.
 */
const NAME = `E2E loan ${RUN_TAG}`;
const OWED = -9_000_000;

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** The figure the net-worth tile draws: the dashboard summary's `net_worth`, live for today. */
async function netWorth(request: APIRequestContext): Promise<number> {
  const res = await request.get("/api/v1/dashboard/summary");
  expect(res.ok(), `summary: ${res.status()}`).toBeTruthy();
  const { net_worth: value } = (await res.json()) as { net_worth: number | null };
  expect(value, "net worth is answerable on this stack").not.toBeNull();
  return value ?? Number.NaN;
}

test("a loan stands in the panel as money owed, and pulls net worth down", async ({ page }) => {
  test.setTimeout(60_000);
  const before = await netWorth(page.request);
  accountId = await createManualAccount(page.request, await csrfHeaders(page.request), {
    iban: `E2ELOAN${RUN_TAG.toUpperCase()}`,
    name: NAME,
    balance: OWED,
    account_kind: "debt",
  });
  const after = await netWorth(page.request);
  expect(after - before, "net worth moves down by the loan, not up").toBeLessThan(-5_000_000);

  // The accounts panel, reached the way `new-surfaces.spec.ts` reaches it: the user menu.
  await page.goto("/");
  await page.getByRole("button", { name: AVATAR_NAME }).first().click();
  await page
    .getByRole("menu", { name: /^account$/i })
    .getByRole("menuitem", { name: /^accounts$/i })
    .click();
  const panel = page.getByRole("dialog", { name: /^accounts$/i });
  const card = panel.locator("div.group.rounded-card", { hasText: NAME });
  await expect(card).toBeVisible({ timeout: 15_000 });
  // The balance reads as owed: a minus before the nine million, however the locale groups it.
  await expect(card.getByTitle("Adjust balance manually")).toHaveText(/−\s*€\s*9\D?000\D?000/);

  // The kind lives in the card's settings. `press`, not `click`: that control lies UNDER the head
  // (`account-card.tsx`), with the name and the balance standing on top of it, so a click at its
  // centre lands on the name's column instead.
  await card.getByRole("button", { name: "Account settings" }).press("Enter");
  await expect(card.getByRole("radio", { name: /loan or mortgage/i })).toHaveAttribute(
    "aria-checked",
    "true",
    { timeout: 10_000 },
  );
  await expect(
    card.getByText("Money owed. It lowers your net worth and is never counted as spendable."),
  ).toBeVisible();
});
