import { test, expect, type Page } from "@playwright/test";

import {
  RUN_TAG,
  addManualRow,
  amsterdamToday,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
} from "./helpers/ledger";

/**
 * THE FIGURES AT THE HEAD OF INSIGHTS, END TO END (#1595). The masthead states what came in, what
 * went out and what was left of the month, and how that differs from a base month, in words and in
 * figures. Every sum and difference is the server's (`services/insights_page.py`); the page picks
 * the words and formats the numbers.
 *
 * TWO HALVES, BECAUSE THIS STACK HOLDS NO BANK ACCOUNT. Insights counts the dashboard's cashflow,
 * which reads linked accounts only (#642), and the isolated stack can seed nothing but hand-kept
 * ones (`helpers/ledger.ts`). So the first test asserts what this stack really answers: a payment
 * on a hand-kept account is no Insights figure, and the masthead puts a dash under each label
 * rather than a zero. The second answers the month request itself, the server's own answer with a
 * synthetic month put in, to measure the half that draws: each figure under its own label,
 * whole euros from cents, and the difference in words. The server's arithmetic, the comparison of
 * a running month with its base included (#1568), stays with the backend's tests.
 */
const PAID = { name: `Insightshop ${RUN_TAG}`, amount: -48.2 };

/** The month on screen, and the month before it: what a synthetic answer compares. */
const SHOWN = amsterdamToday().slice(0, 7);
const BASE = monthBefore(SHOWN);
/** Kept 1,165.44 of 2,400; spent 251.64 less than the month before. Differences as the server
 *  states them, written out rather than worked out here. */
const FIGURES = { income: 2400, spent: 1234.56, over: 1165.44 };
const BEFORE = { income: 2400, spent: 1486.2, over: 913.8 };
const DIFFERENCE = { d_spent: -251.64, d_income: 0, d_over: 251.64 };

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** "2026-09" → "2026-08". */
function monthBefore(month: string): string {
  const day = new Date(`${month}-15T00:00:00Z`);
  day.setUTCMonth(day.getUTCMonth() - 1);
  return day.toISOString().slice(0, 7);
}

/** "2026-08" → "August", the way the masthead names last month (`monthLabel(base, false)`). */
function monthName(month: string): string {
  const format = new Intl.DateTimeFormat("en-GB", { month: "long", timeZone: "UTC" });
  return format.format(new Date(`${month}-15T00:00:00Z`));
}

/** The masthead: the stepper, the sentence and the three figures (`masthead.tsx`). */
function masthead(page: Page) {
  return page.locator('[data-insights="kop"]');
}

/** One of the three figures under the masthead's hairline: its label, value and difference. */
function figure(page: Page, label: string) {
  const named = page.getByText(label, { exact: true });
  return masthead(page).locator("div").filter({ has: named }).last();
}

test("a hand-kept payment is no Insights figure, and the masthead says so", async ({ page }) => {
  test.setTimeout(60_000);
  const headers = await csrfHeaders(page.request);
  const id = await createManualAccount(page.request, headers, {
    iban: `E2EINSIGHTS${RUN_TAG.toUpperCase()}`,
    name: `E2E insights ${RUN_TAG}`,
    balance: 0,
  });
  accountId = id;
  await addManualRow(page.request, headers, {
    account_id: id,
    amount: PAID.amount,
    counterparty_name: PAID.name,
  });

  const res = await page.request.get("/api/v1/insights/month");
  expect(res.ok(), `insights month: ${res.status()} ${await res.text()}`).toBeTruthy();
  const month = (await res.json()) as { figures: object | null; months: string[] };
  expect(month.figures, "no linked account, so no month was measured").toBeNull();
  expect(month.months).toEqual([]);

  await page.goto("/insights");
  await expect(masthead(page)).toBeVisible({ timeout: 15_000 });
  // Received, Spent and Kept: a dash each, never a zero.
  await expect(masthead(page).getByText("—", { exact: true })).toHaveCount(3);
  await expect(page.getByText("After three months Balance can compare.")).toBeVisible();
});

test("the masthead states the server's figures under their own labels", async ({ page }) => {
  test.setTimeout(60_000);
  await page.route(/\/api\/v1\/insights\/month/, async (route) => {
    const real = (await (await route.fetch()).json()) as Record<string, unknown>;
    await route.fulfill({
      json: {
        ...real,
        month: SHOWN,
        months: [BASE, SHOWN],
        first_steppable: SHOWN,
        history: "none",
        // The running month, counted to its 15th: the sentence names that bound (#1568).
        through_day: 15,
        figures: FIGURES,
        compare: {
          prev: {
            base_month: BASE,
            ...BEFORE,
            ...DIFFERENCE,
            same_spent: false,
            same_income: true,
            same_over: false,
            tone: "frugal",
          },
          yoy: null,
          norm: null,
        },
      },
    });
  });

  await page.goto("/insights");
  await expect(masthead(page)).toBeVisible({ timeout: 15_000 });
  const base = monthName(BASE);
  // The sentence: the server's tone, its difference in whole euros, and the day it counts to.
  const sentence = new RegExp(
    `^A frugal month\\. You spent €\\s?252 less than in ${base} up to the 15th, and kept €\\s?1,165\\.$`,
  );
  await expect(masthead(page).getByRole("heading", { level: 1 })).toHaveText(sentence);
  // Each figure under its own label, rounded to the euro, with its own difference.
  await expect(figure(page, "Received").getByText(/^€\s?2,400$/)).toBeVisible();
  await expect(figure(page, "Received")).toContainText(`the same as in ${base}`);
  await expect(figure(page, "Spent").getByText(/^€\s?1,235$/)).toBeVisible();
  await expect(figure(page, "Spent")).toContainText(new RegExp(`€\\s?252 less than in ${base}`));
  await expect(figure(page, "Kept").getByText(/^\+€\s?1,165$/)).toBeVisible();
  await expect(figure(page, "Kept")).toContainText(new RegExp(`€\\s?252 more than in ${base}`));
});
