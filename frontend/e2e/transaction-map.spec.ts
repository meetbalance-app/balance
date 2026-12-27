import { test, expect, type Page } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
} from "./helpers/ledger";

/**
 * THE PLACES MAP IN THE TRANSACTION DRAWER, END TO END (#1381). A card payment's line ends in the
 * place it was made; the drawer shows that place as a pin button, and hovering it opens the map.
 *
 * TWO HALVES, BECAUSE THIS STACK HOLDS NO PLACES. Coordinates come from Balance's own table and
 * nothing is looked up outside any more (#1312); the places list is what fills that table, the
 * isolated stack does not carry it, and no endpoint writes a row. So the first test asserts what
 * this stack really answers (the place is not known yet, and the popover says so in words), and
 * the second answers the coordinates request itself, to measure the half that draws: the map, its
 * one pin and its credit. The tiles are answered too, so the run needs no network.
 */
const TOKEN = `Maptest${RUN_TAG}`;
const PLACE = "NOWHEREVILLE";
// The shape a Dutch bank writes a card payment in: the method, the shop, the terminal, the place.
const CARD_LINE = `BEA, Betaalpas | ${TOKEN.toUpperCase()},PAS301 | NR:1 | ${PLACE}`;
// A transparent pixel: Leaflet asks for tiles, and an image is all an answer has to be.
const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

let accountId: string | null = null;

test.beforeAll(async ({ request }) => {
  const headers = await csrfHeaders(request);
  const id = await createManualAccount(request, headers, {
    iban: `E2EMAP${RUN_TAG.toUpperCase()}`,
    name: `E2E map ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  await addManualRow(request, headers, {
    account_id: id,
    amount: -4.8,
    counterparty_name: CARD_LINE,
  });
});

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** The spec's one row, found on its own account and opened; the place is a button in its drawer. */
async function openTheDrawer(page: Page): Promise<void> {
  expect(accountId, "beforeAll seeded the account").not.toBeNull();
  await page.goto(`/transactions?txn_accs=${accountId}`);
  const row = page.locator("tbody tr", { hasText: new RegExp(TOKEN, "i") });
  await expect(row).toBeVisible({ timeout: 15_000 });
  // A row takes the focus and opens on Enter, the way a keyboard reader opens it; a click would
  // have to find a spot in the row that carries no control of its own.
  await row.press("Enter");
}

test("a place the table does not hold says so, in words", async ({ page }) => {
  test.setTimeout(60_000);
  await openTheDrawer(page);
  // Hover, not click: the pin opens on hover, and a click after that would toggle it shut again.
  await page.getByRole("button", { name: PLACE, exact: true }).hover();
  await expect(page.getByText("Balance doesn't know where this place is yet.")).toBeVisible({
    timeout: 10_000,
  });
});

test("a place the table holds is drawn as a map with one pin and its credit", async ({ page }) => {
  test.setTimeout(60_000);
  await page.route(/\/api\/v1\/transactions\/city-coordinates\?/, (route) =>
    route.fulfill({
      json: {
        query: PLACE,
        city: "Nowhereville",
        latitude: 52.1386,
        longitude: 6.2012,
        country_code: "NL",
        source: "e2e",
      },
    }),
  );
  await page.route(/basemaps\.cartocdn\.com\//, (route) =>
    route.fulfill({ status: 200, contentType: "image/png", body: PIXEL }),
  );

  await openTheDrawer(page);
  await page.getByRole("button", { name: PLACE, exact: true }).hover();

  // The canvas names its place for a screen reader; Leaflet draws the pin as one SVG path.
  const map = page.locator('[aria-label="Map of Nowhereville"]');
  await expect(map).toBeVisible({ timeout: 10_000 });
  await expect(map.locator("path.leaflet-interactive")).toHaveCount(1, { timeout: 10_000 });
  // The credit the tiles ask for, printed under the map rather than lost under its shadow.
  await expect(page.getByRole("link", { name: "OpenStreetMap" })).toBeVisible();
});
