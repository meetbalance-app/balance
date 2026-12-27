import { test, expect, type Page } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  amsterdamToday,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
  hiddenRowsOf,
  rowsOf,
} from "./helpers/ledger";
import { E2E_USERNAME } from "./helpers/session";

/**
 * THE IMPORT'S "POSSIBLE DUPLICATE" STEP, END TO END (#1595, #1545, #1455). A statement line that
 * looks like a booking the account already holds starts unticked. Ticked anyway, Import asks
 * first, with the count. Imported anyway, the server writes the line and hides it behind the
 * booking that was there, and the done panel says how many it hid: the booking counts once.
 *
 * THE STATEMENT IS WRITTEN HERE RATHER THAN KEPT AS A FILE, because its lines must fall on today:
 * the day `addManualRow` books on, and a line is only compared with the rows inside the days its
 * file covers (`services/same_booking.py`, rule 3). It is the ING CSV layout `IngCsvParser` reads,
 * and its own-account column names this spec's account, so the dialog links the file by itself.
 *
 * Deleting the account in `afterAll` takes every row the import wrote with it, the hidden one
 * included, so no undo is needed to leave the ledger as it was.
 */
const ACCOUNT_IBAN = `E2ESUSPECT${RUN_TAG.toUpperCase()}`;
/** Already on the account, typed by hand: the statement's line for it is the suspect. */
const SUSPECT = { name: `Suspectshop ${RUN_TAG}`, amount: -57.19, cell: "57,19" };
/** Two lines the account does not hold yet. */
const OTHERS = [
  { name: `Firstshop ${RUN_TAG}`, amount: -31.62, cell: "31,62" },
  { name: `Secondshop ${RUN_TAG}`, amount: -12.84, cell: "12,84" },
];

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** ING's CSV of the three lines, each paid out today: the amount unsigned, the direction a word. */
function statement(): Buffer {
  const day = amsterdamToday().replace(/-/g, "");
  // ING's own column names and debit word, which `IngCsvParser` matches verbatim.
  const head = "Datum;Naam / Omschrijving;Rekening;Tegenrekening;Af Bij;Bedrag (EUR)"; // allow-dutch: ING's column names
  const rows = [SUSPECT, ...OTHERS];
  const lines = rows.map((row) => `${day};${row.name};${ACCOUNT_IBAN};;Af;${row.cell}`);
  return Buffer.from([head, ...lines].join("\n"), "utf8");
}

test("a suspect line starts unticked, is asked about, and counts once", async ({ page }) => {
  test.setTimeout(90_000);
  const headers = await csrfHeaders(page.request);
  const id = await createManualAccount(page.request, headers, {
    iban: ACCOUNT_IBAN,
    name: `E2E suspect ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  const booked = await addManualRow(page.request, headers, {
    account_id: id,
    amount: SUSPECT.amount,
    counterparty_name: SUSPECT.name,
  });

  await page.goto(`/transactions?txn_accs=${id}`);
  const opener = page.getByRole("button", { name: "Import", exact: true });
  await expect(opener).toBeVisible({ timeout: 15_000 });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Pre-flight review" });
  const file = { name: "e2e-statement.csv", mimeType: "text/csv", buffer: statement() };
  await dialog.locator('input[type="file"]').setInputFiles(file);

  // The review: the suspect unticked and named as one, the other two ticked.
  const line = (name: string) => dialog.locator("tbody tr", { hasText: name });
  await expect(line(SUSPECT.name)).toContainText("Potential duplicate", { timeout: 15_000 });
  await expect(line(SUSPECT.name).getByRole("checkbox")).not.toBeChecked();
  for (const other of OTHERS) {
    await expect(line(other.name).getByRole("checkbox")).toBeChecked();
  }
  await expect(dialog.getByRole("button", { name: "Import 2 transactions" })).toBeEnabled();

  // Ticked anyway, Import asks first: one suspect, and the way to leave it out.
  await line(SUSPECT.name).getByRole("checkbox").check();
  await dialog.getByRole("button", { name: "Import 3 transactions" }).click();
  const ask = page.getByRole("dialog", { name: "Import 1 possible duplicate?" });
  const leaveOut = ask.getByRole("button", { name: "Import only the others (2)" });
  await expect(leaveOut).toBeVisible({ timeout: 10_000 });
  await ask.getByRole("button", { name: "Import anyway" }).click();

  // All three written; the suspect hidden behind the booking that was there, and said.
  const marked = dialog.getByTestId("import-marked-duplicate");
  await expect(marked).toContainText("hidden as duplicates: 1.", { timeout: 15_000 });
  await expect(dialog.getByText("3 transactions imported, 0 duplicates skipped.")).toBeVisible();
  const standing = await rowsOf(page.request, id);
  expect(standing).toHaveLength(3);
  const atThatAmount = standing.filter((row) => Math.abs(row.amount - SUSPECT.amount) < 0.005);
  expect(
    atThatAmount.map((row) => row.id),
    "the booking counts once",
  ).toEqual([booked]);
  const behind = (await hiddenRowsOf(page.request, id)).map((row) => row.duplicate_of_id);
  expect(behind, "the imported line stands behind the booking").toEqual([booked]);
});

/**
 * THE IMPORT IS A TASK ON THE SERVER (#1541). The dialog sends the files once and the server works
 * through them, so the dialog may close while they go in: both files land, and how it went stands
 * on the activity row in the account menu. An import that fails is written to the activity log,
 * so its line is still in the row's list after a reload.
 *
 * IN THIS FILE, NOT ONE OF ITS OWN: the server runs one import at a time and answers a second with
 * 409. The tests of one file run in order on one worker; two files may run side by side.
 */
test.describe("the import runs on the server (#1541)", () => {
  const TASK_IBAN = `E2ETASK${RUN_TAG.toUpperCase()}`;
  let taskAccountId: string | null = null;

  test.afterAll(async ({ request }) => {
    if (!taskAccountId) return;
    await deleteAccount(request, await csrfHeaders(request), taskAccountId);
  });

  /** An ING CSV of lines paid out today on `iban`, which links the file to its account by itself. */
  function ingStatement(iban: string, lines: { name: string; cell: string }[]): Buffer {
    const day = amsterdamToday().replace(/-/g, "");
    const head = "Datum;Naam / Omschrijving;Rekening;Tegenrekening;Af Bij;Bedrag (EUR)"; // allow-dutch: ING's column names
    const body = lines.map((line) => `${day};${line.name};${iban};;Af;${line.cell}`);
    return Buffer.from([head, ...body].join("\n"), "utf8");
  }

  async function openActivityList(page: Page) {
    await page.getByRole("button", { name: new RegExp(`^${E2E_USERNAME}`) }).click();
    await page.locator('[role="menu"] [data-menu-group="app"] [role="menuitem"]').first().click();
    const list = page.locator('[role="menu"] [data-activity-list]');
    await expect(list).toBeVisible();
    return list;
  }

  test("two files go in with the dialog closed, and the activity row has both", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const headers = await csrfHeaders(page.request);
    const id = await createManualAccount(page.request, headers, {
      iban: TASK_IBAN,
      name: `E2E task ${RUN_TAG}`,
      balance: 0,
    });
    taskAccountId = id;
    const first = `e2e-first-${RUN_TAG}.csv`;
    const second = `e2e-second-${RUN_TAG}.csv`;

    await page.goto(`/transactions?txn_accs=${id}`);
    const opener = page.getByRole("button", { name: "Import", exact: true });
    await expect(opener).toBeVisible({ timeout: 15_000 });
    await opener.click();
    const dialog = page.getByRole("dialog", { name: "Pre-flight review" });
    await dialog.locator('input[type="file"]').setInputFiles([
      {
        name: first,
        mimeType: "text/csv",
        buffer: ingStatement(TASK_IBAN, [
          { name: `Taskone ${RUN_TAG}`, cell: "11,11" },
          { name: `Tasktwo ${RUN_TAG}`, cell: "22,22" },
        ]),
      },
      {
        name: second,
        mimeType: "text/csv",
        buffer: ingStatement(TASK_IBAN, [
          { name: `Taskthree ${RUN_TAG}`, cell: "33,33" },
          { name: `Taskfour ${RUN_TAG}`, cell: "44,44" },
        ]),
      },
    ]);
    const importAll = dialog.getByRole("button", { name: "Import 4 transactions" });
    await expect(importAll).toBeEnabled({ timeout: 15_000 });
    await importAll.click();

    // Closed while the files go in: nothing holds the dialog, and the server works on.
    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(dialog).toBeHidden();
    await expect
      .poll(async () => (await rowsOf(page.request, id)).length, { timeout: 30_000 })
      .toBe(4);

    const list = await openActivityList(page);
    for (const name of [first, second]) {
      await expect(
        list.locator('[data-activity-outcome="import"]', { hasText: name }),
      ).toContainText("2 new", { timeout: 15_000 });
    }
  });

  test("an import that fails is still in the activity row's list after a reload", async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const headers = await csrfHeaders(page.request);
    const iban = `E2EFAIL${RUN_TAG.toUpperCase()}`;
    const id = await createManualAccount(page.request, headers, {
      iban,
      name: `E2E fail ${RUN_TAG}`,
      balance: 0,
    });
    const failing = `e2e-fails-${RUN_TAG}.csv`;

    await page.goto(`/transactions?txn_accs=${id}`);
    const opener = page.getByRole("button", { name: "Import", exact: true });
    await expect(opener).toBeVisible({ timeout: 15_000 });
    await opener.click();
    const dialog = page.getByRole("dialog", { name: "Pre-flight review" });
    await dialog.locator('input[type="file"]').setInputFiles({
      name: failing,
      mimeType: "text/csv",
      buffer: ingStatement(iban, [{ name: `Taskfails ${RUN_TAG}`, cell: "5,55" }]),
    });
    const importOne = dialog.getByRole("button", { name: "Import 1 transaction" });
    await expect(importOne).toBeEnabled({ timeout: 15_000 });
    // The account goes between the review and the import, so the import cannot land.
    await deleteAccount(page.request, headers, id);
    await importOne.click();
    await expect(dialog.getByText("Import failed.")).toBeVisible({ timeout: 15_000 });

    await page.reload();
    const list = await openActivityList(page);
    await expect(
      list.locator('[data-activity-outcome="import"]', { hasText: failing }),
    ).toContainText("Import failed");
  });
});
