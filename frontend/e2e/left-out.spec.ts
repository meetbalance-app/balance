import { test, expect, type APIRequestContext, type Page } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  amsterdamToday,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
  rowsOf,
  type CsrfHeaders,
} from "./helpers/ledger";

/**
 * A BOOKING LEFT OUT OF THE TOTALS, AND COUNTED AGAIN, END TO END (#1381, #604). "Exclude from
 * totals" in the row menu marks one booking: the row wears its badge, and the booking leaves every
 * total while its balance stays. "Count in totals again" undoes both.
 *
 * WHICH TOTAL, AND WHY NOT THE DASHBOARD'S. The dashboard's income and spending read linked
 * accounts only (#642), and this stack can seed nothing but hand-kept ones, so its figures would
 * read the same before and after and measure nothing. The spend scope counts every account and
 * leaves a left-out booking out (`report_scope.build_scope`), so the total measured here is the
 * one a report's merchant table computes on the server for today: the left-out shop's line goes,
 * and the kept shop's line stays at its amount.
 */
const KEPT = { name: `Keptshop ${RUN_TAG}`, amount: -64.3 };
const LEFT = { name: `Leftshop ${RUN_TAG}`, amount: -27.45 };

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** Today's spend per merchant in the spend scope, as a report's merchant table computes it. */
async function spendByMerchant(
  request: APIRequestContext,
  headers: CsrfHeaders,
): Promise<Map<string, number>> {
  const day = amsterdamToday();
  const res = await request.post("/api/v1/reports/preview", {
    headers,
    data: {
      from_date: day,
      to_date: day,
      locale: "en",
      runtime_filters: {},
      config_json: {
        layout: [{ widgetId: "merchants", x: 0, y: 0, w: 12, h: 4 }],
        widgets: [
          {
            id: "merchants",
            type: "table",
            datasource: {
              key: "top_merchants_by_volume",
              dimensions: ["merchant"],
              metrics: ["amount"],
              filters: { exclude_internal: true, limit: 500 },
            },
          },
        ],
      },
    },
  });
  expect(res.ok(), `report preview: ${res.status()} ${await res.text()}`).toBeTruthy();
  type Widget = { widget_id: string; dataset: { merchant?: string; amount?: number }[] };
  const { resolved_widgets: widgets } = (await res.json()) as { resolved_widgets: Widget[] };
  const rows = widgets.find((widget) => widget.widget_id === "merchants")?.dataset ?? [];
  return new Map(rows.map((row) => [row.merchant ?? "", row.amount ?? Number.NaN]));
}

/** The account's balance, as the accounts list states it. */
async function balanceOf(request: APIRequestContext, id: string): Promise<number | undefined> {
  const res = await request.get("/api/v1/accounts");
  expect(res.ok(), `accounts: ${res.status()}`).toBeTruthy();
  const accounts = (await res.json()) as { id: string; balance: number }[];
  return accounts.find((account) => account.id === id)?.balance;
}

/** Whether the server holds the booking as left out. */
async function leftOutOnServer(request: APIRequestContext, id: string, rowId: string) {
  return (await rowsOf(request, id)).find((row) => row.id === rowId)?.excluded_from_reports;
}

/** Open the row's own menu and press the one item that toggles it. */
async function fromTheRowMenu(page: Page, rowName: string, item: string): Promise<void> {
  const row = page.locator("tbody tr", { hasText: rowName });
  // The menu sits in the row's hover-revealed actions; a click moves the pointer there first.
  await row.getByRole("button", { name: "More options" }).click();
  await page.getByRole("menuitem", { name: item, exact: true }).getByRole("button").click();
}

test("a left-out booking wears its badge and leaves the totals, and comes back", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const headers = await csrfHeaders(page.request);
  const id = await createManualAccount(page.request, headers, {
    iban: `E2ELEFTOUT${RUN_TAG.toUpperCase()}`,
    name: `E2E left out ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  await addManualRow(page.request, headers, {
    account_id: id,
    amount: KEPT.amount,
    counterparty_name: KEPT.name,
  });
  const leftId = await addManualRow(page.request, headers, {
    account_id: id,
    amount: LEFT.amount,
    counterparty_name: LEFT.name,
  });
  const onServer = () => leftOutOnServer(page.request, id, leftId);
  const balance = await balanceOf(page.request, id);
  expect(balance).toBeCloseTo(KEPT.amount + LEFT.amount, 2);
  const counted = await spendByMerchant(page.request, headers);
  expect(counted.get(LEFT.name), "counted before it is left out").toBeCloseTo(-LEFT.amount, 2);

  await page.goto(`/transactions?txn_accs=${id}`);
  const left = page.locator("tbody tr", { hasText: LEFT.name });
  const kept = page.locator("tbody tr", { hasText: KEPT.name });
  await expect(left).toBeVisible({ timeout: 15_000 });
  await expect(left.getByTestId("left-out-badge")).toHaveCount(0);

  await fromTheRowMenu(page, LEFT.name, "Exclude from totals");
  await expect(left.getByTestId("left-out-badge")).toHaveText("Not in totals", {
    timeout: 10_000,
  });
  await expect(kept.getByTestId("left-out-badge")).toHaveCount(0);
  await expect.poll(onServer, { timeout: 10_000 }).toBe(true);
  // Out of the total, the other booking still in it at its amount, and the balance unchanged.
  const leftOut = await spendByMerchant(page.request, headers);
  expect(leftOut.has(LEFT.name), "the left-out booking is in no total").toBe(false);
  expect(leftOut.get(KEPT.name), "the kept booking still is").toBeCloseTo(-KEPT.amount, 2);
  expect(await balanceOf(page.request, id)).toBeCloseTo(balance ?? Number.NaN, 2);

  await fromTheRowMenu(page, LEFT.name, "Count in totals again");
  await expect(left.getByTestId("left-out-badge")).toHaveCount(0, { timeout: 10_000 });
  await expect.poll(onServer, { timeout: 10_000 }).toBe(false);
  const countedAgain = await spendByMerchant(page.request, headers);
  expect(countedAgain.get(LEFT.name), "counted again").toBeCloseTo(-LEFT.amount, 2);
});
