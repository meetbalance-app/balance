import { test, expect } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
  rowsOf,
} from "./helpers/ledger";

/**
 * ANSWERING ON THE QUESTION SCREEN, END TO END (#1381). The component test drives the card with
 * the answer mocked; this one answers a real question in a browser and reads the ledger back.
 *
 * THE QUESTION IS SEEDED, NOT FOUND. A row typed by hand that nothing files waits as a question
 * (`questions.waiting_conditions`, #1358), and one question covers every row of its party. The
 * screen shows one open question at a time, and a round puts the party with the most rows first:
 * eight here, where the most any other spec gives one party is three (the report chain's
 * employer). The round is started through the API after the rows exist, so its snapshot holds
 * this question first, whatever round an earlier visit left behind.
 *
 * THE PARTY IS TWO WORDS. An answer teaches the name as an alias, and a name of three words or
 * more also teaches its first two (`merchant_lookup.merchant_name_variants`): "E2E question"
 * without the tag would then file the next run's party before it could be asked.
 *
 * WHAT STAYS BEHIND, said rather than hidden. The alias is deleted in `afterAll` and read back
 * gone. The memory row the answer writes names this run's tag only, and no endpoint removes it;
 * the round stays in the reader's state, as it does after any visit to the screen.
 */
const PARTY = `Questionparty ${RUN_TAG}`;
const AMOUNTS = [-41.5, -38.25, -52, -47.75, -12.1, -63.4, -29.9, -18.65];

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  const headers = await csrfHeaders(request);
  type Alias = { alias_id: number; source: string };
  const aliases = async () => {
    const res = await request.get("/api/v1/system/merchants/search", { params: { q: RUN_TAG } });
    expect(res.ok(), `alias search: ${res.status()}`).toBeTruthy();
    return ((await res.json()) as Alias[]).filter((alias) => alias.source === "user");
  };
  for (const alias of await aliases()) {
    const gone = await request.delete(`/api/v1/system/merchants/aliases/${alias.alias_id}`, {
      headers,
    });
    expect([204, 404], `cleanup alias: ${gone.status()}`).toContain(gone.status());
  }
  expect(await aliases(), "no alias this run taught survives").toEqual([]);
  if (accountId) await deleteAccount(request, headers, accountId);
});

test("one answer on the question screen files every row of the party", async ({ page }) => {
  test.setTimeout(60_000);
  const headers = await csrfHeaders(page.request);
  const id = await createManualAccount(page.request, headers, {
    iban: `E2EQUESTIONS${RUN_TAG.toUpperCase()}`,
    name: `E2E questions ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  for (const amount of AMOUNTS) {
    await addManualRow(page.request, headers, { account_id: id, amount, counterparty_name: PARTY });
  }
  const waiting = (await rowsOf(page.request, id)).every(
    (row) => row.category_id === null || row.category_id === "cat_uncategorized",
  );
  expect(waiting, "nothing filed the seeded rows, so they wait for an answer").toBe(true);
  const round = await page.request.post("/api/v1/questions/round", { headers });
  expect(round.ok(), `round: ${round.status()} ${await round.text()}`).toBeTruthy();

  await page.goto("/questions");
  // The open question names its party once, and one line of facts under it (her brief of 25 September).
  const card = page.locator("section.card", { has: page.getByText(PARTY, { exact: true }) });
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.getByText(new RegExp(`^${AMOUNTS.length} transactions · `))).toBeVisible();

  // With a guess from the engine the picker opens behind "Something else…"; a party nothing knows
  // has no chips, and the picker already stands open in their place (#1890). The picker renders
  // with the card, so once the card is visible the check below is not a race.
  const picker = card.getByRole("dialog", { name: "Choose a category" });
  if (!(await picker.isVisible())) {
    await card.getByRole("button", { name: /^something else/i }).click();
  }
  await picker.getByPlaceholder("Search categories…").fill("Groceries");
  await picker
    .getByRole("button", { name: /groceries/i })
    .first()
    .click();

  // One answer, every row: the bulk path filed all eight, not only the one the card showed.
  const filed = async () => (await rowsOf(page.request, id)).map((row) => row.category_id);
  await expect.poll(filed, { timeout: 10_000 }).toEqual(AMOUNTS.map(() => "cat_groceries"));
  // And the question is gone: its rows no longer wait.
  await expect(page.getByText(PARTY, { exact: true })).toHaveCount(0, { timeout: 10_000 });
});
