import { spawnSync } from "node:child_process";
import { randomInt } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { test, expect, type Page } from "@playwright/test";

/**
 * THE REPORT CHAIN, END TO END — one signed-in run through the five acts a report goes through
 * (#148, G1 of the readers' programme of 13 September): compose in the builder · see the figures
 * render · download the workbook · save as a template and open it again · set a recurring send.
 *
 * WHY ONE SPEC AND NOT FIVE. Every existing test of these acts mocks the neighbour it depends on
 * — the studio tests answer the planner by hand, the planner tests never open a browser, and the
 * send tests stub the render. Each is green on its own and the chain between them was measured
 * broken twice this month (a scheduled send with a chart failed for a week while 2,400 tests were
 * green; the template render route was unreachable from the harness). This spec holds the chain
 * itself, on the isolated stack `scripts/e2e_local.sh` starts.
 *
 * THE LEDGER IS SEEDED THROUGH THE API, on a manual account: a builder over an empty ledger draws
 * "no payments in this period" on every block, which is correct and measures nothing. Three rows
 * in the current month make the figures real.
 *
 * THE SECOND TEST IS THE MEASUREMENT STEP (block H of the same programme): the rows the readers
 * could only mark "not measured", because they are facts about a running browser or about the
 * bytes of a produced PDF and no reading of the source can settle them. Seven are measured here,
 * on their own seeded ledger, and the table goes to `MEASUREMENT_OUT` (default
 * `test-results/METING-ongemeten-13sep.md`) — so the record the maintainer keeps is a copy of a
 * measurement, never a transcription of one. Two are not here and cannot be: the statement's
 * comparison column and the sparkline draw cashflow figures, and the cashflow scope reads bank
 * accounts only (#642, `report_scope.py`) — a ledger of hand-kept accounts, which is all this
 * stack can seed, says "account not connected" on both. Those two are measured on the review
 * instance, whose demo dataset has synced accounts.
 */

/* EVERY NAME THIS SPEC WRITES IS ITS RUN'S OWN (#2138), so its cleanup deletes exactly what it
   wrote and nothing else. They were fixed, and two runs of the file met: under `--repeat-each`
   one copy's `afterAll` deleted the account the other was booking on (the same IBAN is the same
   account, `POST /accounts?force=true` takes it over) — "manual row: 404 Account not found", then a
   500 on the next row — and a category an earlier run had archived came back archived ("Category
   'cat_e2e_measure_b' is archived; no row can be filed under it"), which a retry meets as well.
   Per run of the file, not per worker as `RUN_TAG` is: a worker runs the next copy after this one.
   Letters only: H9 reads a category's amount as the first cell of its row that holds a digit.
   From node:crypto, not Math's: the tag goes into an IBAN, which CodeQL reads as a security
   context (js/insecure-randomness). */
let run = "";
test.beforeAll(() => {
  run = Array.from({ length: 6 }, () => String.fromCharCode(97 + randomInt(26))).join("");
});
const named = {
  get report() {
    return `E2E chain report ${run}`;
  },
  get template() {
    return `E2E chain template ${run}`;
  },
  get recipient() {
    return `chain-${run}@example.com`;
  },
  get chainIban() {
    return `E2ECHAIN${run.toUpperCase()}`;
  },
  get measureReport() {
    return `E2E measurement 13 September ${run}`;
  },
  get measureAccount() {
    return `E2E measurement ${run}`;
  },
  get measureIban() {
    return `E2EMEASURE${run.toUpperCase()}`;
  },
  get renamedA() {
    return `Measure A renamed ${run}`;
  },
};
const MEASURE_CATEGORY_A = {
  get id() {
    return `cat_e2e_measure_a_${run}`;
  },
  get name() {
    return `Measure A ${run}`;
  },
};
const MEASURE_CATEGORY_B = {
  get id() {
    return `cat_e2e_measure_b_${run}`;
  },
  get name() {
    return `Measure B ${run}`;
  },
};
/** Seven digits before the decimal point — the widest figure her §5 asks the column to reserve. */
const SEVEN_DIGITS = 1234567.89;
const SEVEN_DIGITS_NAME = "Vereniging van Eigenaren Keizersgracht 12-125";
/** Enough merchants that the table cannot fit one sheet, so the PDF has a head to compare. */
const MERCHANTS = 60;

async function csrfHeaders(page: Page): Promise<Record<string, string>> {
  const me = await page.request.get("/api/v1/auth/me");
  expect(me.ok(), "the session is signed in").toBeTruthy();
  const { csrf_token: token } = (await me.json()) as { csrf_token: string };
  return { "x-csrf-token": token };
}

async function seedLedger(page: Page): Promise<string> {
  const headers = await csrfHeaders(page);
  const account = await page.request.post("/api/v1/accounts", {
    headers,
    data: { iban: named.chainIban, name: "E2E cash", balance: 0, currency: "EUR" },
    params: { force: "true" },
  });
  expect(account.ok(), `manual account: ${account.status()} ${await account.text()}`).toBeTruthy();
  const { id } = (await account.json()) as { id: string };
  const today = installationToday();
  const month = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
  const rows = [
    { amount: 2500, description: "Salary", counterparty_name: "Employer", day: "02" },
    { amount: -120.5, description: "Groceries", counterparty_name: "Albert Heijn", day: "03" },
    { amount: -45, description: "Fuel", counterparty_name: "Shell", day: "04" },
  ];
  for (const row of rows) {
    const res = await page.request.post("/api/v1/transactions/manual", {
      headers,
      data: {
        account_id: id,
        booking_date: `${month}-${row.day}`,
        amount: row.amount,
        description: row.description,
        counterparty_name: row.counterparty_name,
      },
    });
    expect(res.ok(), `manual row: ${res.status()} ${await res.text()}`).toBeTruthy();
  }
  return id;
}

/* THE SPEC LEAVES THE DATABASE AS IT FOUND IT — WITHOUT EXCEPTION. The suite shares one
   throwaway database across its specs, and everything this one writes is read by some screen:
   the three rows sat uncategorised in the current month, which is what /budgets draws an inbox
   picker for, and budgets-overflow.spec.ts counted five comboboxes on a row that had never
   changed (#1126). The schedule and the two saved documents had no reader yet — "yet" being the
   word the rows had too. So every act is undone here, by the name or address the test gave it:
   the schedule, the report and the template (deleting a template takes its versions, runs and
   any schedule still on it — reports.py, her section 24), then the manual accounts with
   `force=true`, which takes their transactions (FK cascade, accounts.py), then the two
   measurement categories, which are free once no row names them. Each list is read back
   afterwards, so a cleanup that silently stopped working fails here rather than two specs over.
   Runs whether the tests above passed or not. */
const seededAccountIds: string[] = [];

test.afterAll(async ({ request }) => {
  const me = await request.get("/api/v1/auth/me");
  expect(me.ok(), "the session is signed in").toBeTruthy();
  const { csrf_token: token } = (await me.json()) as { csrf_token: string };
  const headers = { "x-csrf-token": token };

  type Subscription = { id: string; recipient_email?: string; recipients?: string[] };
  const ours = (s: Subscription) =>
    s.recipient_email === named.recipient || (s.recipients ?? []).includes(named.recipient);
  const listSubscriptions = async () =>
    (await (await request.get("/api/v1/reports/subscriptions")).json()) as Subscription[];
  for (const s of (await listSubscriptions()).filter(ours)) {
    const gone = await request.delete(`/api/v1/reports/subscriptions/${s.id}`, { headers });
    expect(gone.ok(), `cleanup schedule: ${gone.status()} ${await gone.text()}`).toBeTruthy();
  }

  type Template = { id: string; name: string; is_system: boolean };
  const ownNames = new Set([named.report, named.template, named.measureReport]);
  const ownDocument = (t: Template) => !t.is_system && ownNames.has(t.name);
  const listTemplates = async () =>
    (await (await request.get("/api/v1/reports/templates")).json()) as Template[];
  for (const t of (await listTemplates()).filter(ownDocument)) {
    const gone = await request.delete(`/api/v1/reports/templates/${t.id}`, { headers });
    expect(gone.ok(), `cleanup ${t.name}: ${gone.status()} ${await gone.text()}`).toBeTruthy();
  }

  // Taken out of the list as they go: a second run of this file on the same worker keeps the
  // module, and deleted the first run's accounts again ("cleanup ledger: 404").
  const accountIds = seededAccountIds.splice(0);
  for (const accountId of accountIds) {
    const gone = await request.delete(`/api/v1/accounts/${accountId}`, {
      headers,
      params: { force: "true" },
    });
    expect(gone.status(), `cleanup ledger: ${gone.status()} ${await gone.text()}`).toBe(204);
  }

  // The measurement renames one category and deletes it mid-test; whichever of the two is still
  // there goes now, hard, which the endpoint refuses while a row or a rule still names it — so a
  // leftover row would be reported here rather than left behind. The rules go first: re-filing a
  // row by hand teaches the categoriser, and the rule it wrote names the category.
  type Rule = { id: string; category_id: string | null };
  const measurementCategoryIds = new Set([MEASURE_CATEGORY_A.id, MEASURE_CATEGORY_B.id]);
  const rules = (await (await request.get("/api/v1/rules")).json()) as Rule[];
  for (const rule of rules.filter(
    (r) => r.category_id && measurementCategoryIds.has(r.category_id),
  )) {
    const gone = await request.delete(`/api/v1/rules/${rule.id}`, { headers });
    expect(
      gone.ok(),
      `cleanup rule ${rule.id}: ${gone.status()} ${await gone.text()}`,
    ).toBeTruthy();
  }
  for (const category of [MEASURE_CATEGORY_A, MEASURE_CATEGORY_B]) {
    const gone = await request.delete(`/api/v1/categories/${category.id}`, {
      headers,
      params: { hard: "true" },
    });
    if (gone.status() === 409) {
      // THE APP KEEPS ITS MEMORY OF A CORRECTION. Re-filing a row by hand writes a
      // categorisation-feedback row that names the category it was corrected TO
      // (`categorization_feedback.corrected_category_id`, RESTRICT), and no endpoint removes
      // it — that memory is the categoriser's, not the test's. The category is archived then,
      // which is what the categories screen does, and the archive is read back below.
      const archived = await request.delete(`/api/v1/categories/${category.id}`, { headers });
      expect(archived.status(), `archive ${category.id}: ${await archived.text()}`).toBe(204);
      continue;
    }
    expect(
      [204, 404],
      `cleanup category ${category.id}: ${gone.status()} ${await gone.text()}`,
    ).toContain(gone.status());
  }

  expect((await listSubscriptions()).filter(ours), "no schedule to the address survives").toEqual(
    [],
  );
  expect((await listTemplates()).filter(ownDocument), "no saved document survives").toEqual([]);
  // The default list is the categories screen: it carries no archived category, so a
  // measurement category still on it was neither deleted nor archived.
  type Category = { id: string };
  const categories = (await (await request.get("/api/v1/categories")).json()) as Category[];
  expect(
    categories.filter((c) => measurementCategoryIds.has(c.id)).map((c) => c.id),
    "no measurement category remains on the categories screen",
  ).toEqual([]);
  for (const accountId of accountIds) {
    const left = await request.get("/api/v1/transactions", {
      params: { account_id: accountId, page_size: 5 },
    });
    expect(left.ok()).toBeTruthy();
    const { items } = (await left.json()) as { items: unknown[] };
    expect(items, "no seeded row survives").toEqual([]);
  }
});

const paper = (page: Page) => page.locator("[data-paper-stack] [data-widget-id]");

async function openMenuItem(page: Page, key: string): Promise<void> {
  await page.getByRole("button", { name: /^more$|^meer$/i }).click();
  await page.locator(`[data-menu-item="${key}"]`).click();
}

/* ------------------------------------------------------------------------------------------ */
/* THE MEASUREMENT STEP'S OWN HELPERS.                                                          */
/* ------------------------------------------------------------------------------------------ */

function isoDate(day: Date): string {
  const y = day.getFullYear();
  const m = String(day.getMonth() + 1).padStart(2, "0");
  const d = String(day.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/** The installation's calendar day as a local `Date`: Europe/Amsterdam, the isolated stack's
 *  zone. The runner's clock is UTC, another day for two hours every night, and a month seeded by
 *  it was then not the month the app calls "this month" (#1862). */
function installationToday(): Date {
  const [y, m, d] = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Amsterdam" })
    .format(new Date())
    .split("-")
    .map(Number);
  return new Date(y!, m! - 1, d!);
}

/** A date in the month `offset` months from today's, clamped so nothing lands after today. */
function dayInMonth(offset: number, day: number): string {
  const today = installationToday();
  const year = today.getFullYear();
  const month = today.getMonth() + offset;
  const last = offset === 0 ? today.getDate() : new Date(year, month + 1, 0).getDate();
  return isoDate(new Date(year, month, Math.min(day, last)));
}

interface SeedRow {
  amount: number;
  description: string;
  counterparty_name: string;
  booking_date: string;
  category_id?: string;
}

/** What the measurement ledger holds, and why each row is there. */
function measurementRows(): SeedRow[] {
  const rows: SeedRow[] = [];
  const purchase = (
    amount: number,
    counterparty: string,
    booking_date: string,
    category_id?: string,
  ): SeedRow => ({
    amount,
    description: "Purchase",
    counterparty_name: counterparty,
    booking_date,
    category_id,
  });
  // LAST MONTH: a second month of activity, so the line chart has two points and the merchants
  // table's period is not the whole ledger.
  rows.push({
    amount: 2500,
    description: "Salary",
    counterparty_name: "Employer",
    booking_date: dayInMonth(-1, 2),
  });
  for (let i = 1; i <= 5; i++) {
    rows.push(purchase(-80, `Merchant ${String(i).padStart(2, "0")}`, dayInMonth(-1, 2 + i)));
  }
  rows.push(purchase(-30, "Shop A", dayInMonth(-1, 8), MEASURE_CATEGORY_A.id));
  rows.push(purchase(-20, "Shop B", dayInMonth(-1, 9), MEASURE_CATEGORY_B.id));
  // THIS MONTH: sixty merchants so the table breaks over a sheet (H4), the seven-digit figure the
  // amount column must hold whole (H7), and the two categories that get renamed and re-filed (H9).
  rows.push({
    amount: 2500,
    description: "Salary",
    counterparty_name: "Employer",
    booking_date: dayInMonth(0, 2),
  });
  for (let i = 1; i <= MERCHANTS; i++) {
    rows.push(
      purchase(-(10 + i), `Merchant ${String(i).padStart(2, "0")}`, dayInMonth(0, 1 + (i % 28))),
    );
  }
  rows.push(purchase(-SEVEN_DIGITS, SEVEN_DIGITS_NAME, dayInMonth(0, 5)));
  rows.push(purchase(-40, "Shop A", dayInMonth(0, 10), MEASURE_CATEGORY_A.id));
  rows.push(purchase(-50, "Shop A", dayInMonth(0, 11), MEASURE_CATEGORY_A.id));
  rows.push(purchase(-60, "Shop B", dayInMonth(0, 12), MEASURE_CATEGORY_B.id));
  return rows;
}

/** This month's spend in category B once A's rows are re-filed into it (H9): 60 + 40 + 50. */
const CATEGORY_B_AFTER_REFILE = 150;
/** This month's spend in category A before the re-file (H9): 40 + 50. */
const CATEGORY_A_BEFORE_REFILE = 90;

async function seedMeasurementLedger(page: Page, headers: Record<string, string>): Promise<string> {
  for (const category of [MEASURE_CATEGORY_A, MEASURE_CATEGORY_B]) {
    const res = await page.request.post("/api/v1/categories", {
      headers,
      data: { id: category.id, name: category.name },
    });
    // 409 is a leftover of a run that died before its cleanup; the name is what matters.
    expect([201, 409], `category ${category.id}: ${res.status()} ${await res.text()}`).toContain(
      res.status(),
    );
    if (res.status() === 409) {
      const fixed = await page.request.patch(`/api/v1/categories/${category.id}`, {
        headers,
        data: { name: category.name },
      });
      expect(fixed.ok(), `category ${category.id} name: ${fixed.status()}`).toBeTruthy();
    }
  }
  const account = await page.request.post("/api/v1/accounts", {
    headers,
    data: { iban: named.measureIban, name: named.measureAccount, balance: 0, currency: "EUR" },
    params: { force: "true" },
  });
  expect(account.ok(), `manual account: ${account.status()} ${await account.text()}`).toBeTruthy();
  const { id } = (await account.json()) as { id: string };
  for (const row of measurementRows()) {
    const res = await page.request.post("/api/v1/transactions/manual", {
      headers,
      data: { account_id: id, ...row },
    });
    expect(res.ok(), `manual row: ${res.status()} ${await res.text()}`).toBeTruthy();
  }
  return id;
}

/**
 * The report the measurements are taken on: a line chart (H5's SVG text), a table per category
 * (H9) and a table per merchant (H4, H7). Composed as JSON rather than clicked together, because
 * the acts of composing are the FIRST test's subject; here the paper is the instrument. Every
 * datasource is one the spend or activity scope answers, because those count hand-kept accounts
 * and the cashflow scope does not (#642). The report filter keeps every other account out, so a
 * figure is this ledger's and not some other spec's.
 */
function measurementConfig(excludeAccountIds: string[]) {
  const transactions = { exclude_internal: true };
  return {
    layout: [
      { widgetId: "m1", x: 0, y: 0, w: 12, h: 4 },
      { widgetId: "m3", x: 0, y: 4, w: 6, h: 4 },
      { widgetId: "m4", x: 0, y: 8, w: 12, h: 7 },
    ],
    widgets: [
      {
        id: "m1",
        type: "line",
        datasource: {
          key: "transaction_volume_trend",
          dimensions: ["month"],
          metrics: ["volume", "transaction_count"],
          filters: transactions,
        },
        style: { title: "Activity" },
      },
      {
        id: "m3",
        type: "table",
        datasource: {
          key: "budget_vs_actual_envelope",
          dimensions: ["category"],
          metrics: ["actual"],
          filters: transactions,
        },
        style: { title: "Categories" },
      },
      {
        id: "m4",
        type: "table",
        datasource: {
          key: "top_merchants_by_volume",
          dimensions: ["merchant"],
          metrics: ["amount", "transaction_count"],
          filters: { ...transactions, limit: 500 },
        },
        style: { title: "Merchants" },
      },
    ],
    filters: { exclude_account_ids: excludeAccountIds },
  };
}

interface MeasureRow {
  id: string;
  row: string;
  measured: string;
  expected: string;
  ok: boolean;
}

const digitsOf = (text: string) => text.replace(/\D/g, "");

/** The words of a PDF with their boxes, per page, as poppler lays them out. */
function pdfWordBoxes(pdf: Buffer): Array<Array<{ x: number; y: number; text: string }>> | null {
  const run = spawnSync("pdftotext", ["-bbox-layout", "-", "-"], {
    input: pdf,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (run.error || run.status !== 0) return null;
  // `&amp;` LAST: unescaped first, `&amp;lt;` would come out as `<` — a word read twice over.
  const decode = (s: string) =>
    s
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/&amp;/g, "&");
  return run.stdout
    .toString("utf8")
    .split(/<page /)
    .slice(1)
    .map((chunk) =>
      [
        ...chunk.matchAll(
          /<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="[\d.]+">([^<]*)<\/word>/g,
        ),
      ].map((m) => ({ x: Number(m[1]), y: Number(m[2]), text: decode(m[3] ?? "") })),
    );
}

/**
 * On every page, the lines that carry all of `tokens` as whole words — a table's head row — and
 * the x each token stands at. A head that appears on two pages appears twice in the result.
 */
function headLines(
  pages: Array<Array<{ x: number; y: number; text: string }>>,
  tokens: string[],
): Array<{ page: number; xs: Record<string, number> }> {
  const found: Array<{ page: number; xs: Record<string, number> }> = [];
  pages.forEach((words, index) => {
    const byLine = new Map<number, Array<{ x: number; text: string }>>();
    for (const word of words) {
      const key = Math.round(word.y * 2) / 2;
      const line = byLine.get(key) ?? [];
      line.push({ x: word.x, text: word.text });
      byLine.set(key, line);
    }
    for (const line of byLine.values()) {
      const xs: Record<string, number> = {};
      for (const token of tokens) {
        const hit = line.find((w) => w.text === token);
        if (hit) xs[token] = hit.x;
      }
      if (Object.keys(xs).length === tokens.length) found.push({ page: index + 1, xs });
    }
  });
  return found;
}

function writeMeasurementTable(rows: MeasureRow[], context: string): string {
  const out = path.resolve(
    process.cwd(),
    process.env.MEASUREMENT_OUT ?? "test-results/METING-ongemeten-13sep.md",
  );
  mkdirSync(path.dirname(out), { recursive: true });
  // A markdown cell: the backslash first, then the pipe it would otherwise escape.
  const cell = (text: string) =>
    text.replace(/\\/g, "\\\\").replace(/\|/g, "\\|").replace(/\n/g, " ");
  const lines = [
    "# Measurement — the rows of 13 September that only a browser or the PDF bytes could settle",
    "",
    `Measured by \`frontend/e2e/report-chain.spec.ts\` (the measurement step behind the chain), ${context}.`,
    "Nothing below is read from the source: every value is a DOM or PDF measurement.",
    "",
    "| # | row | measured | expected | outcome |",
    "|---|---|---|---|---|",
    ...rows.map(
      (r) =>
        `| ${r.id} | ${cell(r.row)} | ${cell(r.measured)} | ${cell(r.expected)} | ${r.ok ? "GEBOUWD" : "NIET"} |`,
    ),
    "",
    "H10 (twelve templates as A4 · the collect line) is not in this step: it is a comparison against her drawings and runs through the design harness (frontend/harness/design/README.md).",
    "",
  ];
  writeFileSync(out, lines.join("\n"));
  return out;
}

test.describe("the report chain", () => {
  test("compose · render · workbook · template · schedule, in one signed-in run", async ({
    page,
  }) => {
    /* THE WAITS BELOW ADD UP TO 145s, and the budget gate holds a test to the time it declares:
       a compose on a cold server is the slow act, the rest is seconds. */
    test.setTimeout(150_000);
    seededAccountIds.push(await seedLedger(page));

    // 1 — COMPOSE. The builder opens on the first of her twelve; add a block from the palette.
    await page.goto("/insights/builder");
    await expect(paper(page).first()).toBeVisible({ timeout: 20_000 });
    const before = await paper(page).count();
    await page.locator('[data-library-section="blocks"]').click();
    await page.locator('[data-add-widget="table"]').first().click();
    await expect(paper(page)).toHaveCount(before + 1);

    // 2 — RENDER. The figures are the planner's, drawn on the paper: at least one money figure
    // stands in a block, which an empty ledger could not produce. A VISIBLE one: since H4 a
    // figure column's head also carries its widest value on a zero-height, aria-hidden line —
    // the column's reserve, not a figure a reader sees.
    const shownFigure = '[data-paper-stack] [data-widget-id] .num:not([aria-hidden="true"])';
    await expect(page.locator(shownFigure).first()).toBeVisible({ timeout: 20_000 });
    const figures = await page.locator(shownFigure).allTextContents();
    expect(
      figures.some((text) => /\d/.test(text)),
      "at least one figure on the paper carries a digit",
    ).toBeTruthy();

    // 3 — WORKBOOK. The Excel dialog hands back a real .xlsx.
    await openMenuItem(page, "downloadExcel");
    const [download] = await Promise.all([
      page.waitForEvent("download", { timeout: 30_000 }),
      page.locator("[data-excel-save]").click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/\.xlsx$/);
    const stream = await download.createReadStream();
    let bytes = 0;
    for await (const chunk of stream) bytes += chunk.length;
    expect(bytes, "the workbook has content").toBeGreaterThan(1000);

    // 4 — SAVE AS A REPORT (a schedule hangs on a saved report), then AS A TEMPLATE, and open
    // the template again from the library: it comes in behind the report, never in its place.
    await openMenuItem(page, "saveAsNewReport");
    await page.locator("[data-save-as-name]").fill(named.report);
    await page.locator("[data-save-as-submit]").click();
    await expect(page.locator("[data-save-as-name]")).toHaveCount(0);
    await expect(page.locator('[data-save-state="saved"]')).toBeVisible({ timeout: 15_000 });

    /* WAIT FOR THE SERVER'S LIST, NOT THE ROW (#2138). Saving the template draws its row at once
       from the answer to the POST, and the same POST invalidates the template list, so a GET
       follows. When that GET lands, the studio replaces every saved report with the server's
       copy, the open one included. A click on the row before it lands appended the template to
       the canvas, and the GET then put back the report's seven blocks before the autosave ran:
       18 flaky first attempts on CI (21-22 October), every one "Expected: > 7, Received: 7",
       with the POST, the GET and a preview in the backend log and no PATCH. */
    const listed = page.waitForResponse(
      async (res) =>
        res.request().method() === "GET" &&
        new URL(res.url()).pathname === "/api/v1/reports/templates" &&
        (await res.text()).includes(named.template),
    );
    await openMenuItem(page, "saveAsTemplate");
    await page.locator("[data-save-as-name]").fill(named.template);
    await page.locator("[data-save-as-submit]").click();
    await expect(page.locator("[data-save-as-name]")).toHaveCount(0);
    await listed;

    await page.locator('[data-library-section="templates"]').click();
    const own = page.locator("article", { hasText: named.template }).first();
    await expect(own).toBeVisible({ timeout: 15_000 });
    const beforeReopen = await paper(page).count();
    await own.locator("[data-template-select]").click();
    await expect
      .poll(async () => paper(page).count(), { timeout: 15_000 })
      .toBeGreaterThan(beforeReopen);

    // 5 — SCHEDULE. A recurring send on the saved report, verified through the read model.
    await openMenuItem(page, "recurring");
    // Typed, then Inschakelen — the plain act. A chip on blur used to move the button under the
    // pointer between mousedown and mouseup, and the click landed on nothing (13 September).
    await page.locator("[data-schedule-add]").fill(named.recipient);
    const [created] = await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes("/reports/subscriptions") && res.request().method() === "POST",
        { timeout: 15_000 },
      ),
      page.locator("[data-schedule-enable]").click(),
    ]);
    expect(created.status(), `the schedule was refused: ${await created.text()}`).toBe(201);
    await expect(page.locator("[data-schedule-on]")).toBeVisible({ timeout: 15_000 });
    const list = await page.request.get("/api/v1/reports/subscriptions");
    expect(list.ok()).toBeTruthy();
    const subscriptions = (await list.json()) as Array<{
      is_active: boolean;
      recipients?: string[];
      recipient_email?: string;
    }>;
    expect(
      subscriptions.some(
        (s) =>
          s.is_active &&
          ((s.recipients ?? []).includes(named.recipient) || s.recipient_email === named.recipient),
      ),
      "the schedule exists, active, to the address given",
    ).toBeTruthy();
  });

  /* THE MEASUREMENT STEP — block H. Seven rows, each measured where the readers said it could
     only be measured: in the browser (H1 H2 H3 H5 H7 H9) or out of the PDF bytes (H4). Every row
     is recorded whether it holds or not, the table is written, and only then does the test go red
     on the rows that did not hold — so one failed measurement never hides the other six. */
  test("the measurements of 13 September — in the browser and out of the PDF bytes", async ({
    page,
  }) => {
    /* THE WAITS BELOW ADD UP TO 240s; the slow acts are the first resolve on a cold planner and
       a PDF render on a cold browser. */
    test.setTimeout(250_000);
    const rows: MeasureRow[] = [];
    const record = (id: string, row: string, measured: string, expected: string, ok: boolean) =>
      rows.push({ id, row, measured, expected, ok });

    /* 1320 WIDE: the app's column is 1300 with a 26px inset, so the column's left line stands at
       (window − 1300) / 2 + 26 — her 36 at 1320 with no scrollbar, and 31 when the browser keeps
       a 10px gutter for one (`scrollbar-gutter: stable`, and this Chromium reserves it). The
       number follows the window; what is measured is that the mark, the bar and the rail share
       it, and that it is the line the arithmetic names. */
    await page.setViewportSize({ width: 1320, height: 900 });
    const headers = await csrfHeaders(page);
    const accountId = await seedMeasurementLedger(page, headers);
    seededAccountIds.push(accountId);
    const accounts = (await (await page.request.get("/api/v1/accounts")).json()) as Array<{
      id: string;
    }>;
    const created = await page.request.post("/api/v1/reports/templates", {
      headers,
      data: {
        name: named.measureReport,
        description: null,
        category: "builder",
        config_json: measurementConfig(accounts.map((a) => a.id).filter((id) => id !== accountId)),
      },
    });
    expect(created.ok(), `report: ${created.status()} ${await created.text()}`).toBeTruthy();

    await page.goto("/insights/builder");
    await expect(paper(page).first()).toBeVisible({ timeout: 20_000 });
    await page.locator('[data-library-section="templates"]').click();
    const row = page.locator("article", { hasText: named.measureReport }).first();
    await expect(row).toBeVisible({ timeout: 15_000 });
    const merchants = page.locator('[data-paper-stack] [data-widget-id="m4"]');
    /* THE REPORT ON THE CANVAS IS THE STATE THIS NEEDS, not the click (#2138). Once on CI (run
       39667786446) the click on the row came while the builtin's first resolve was still running,
       and nothing switched: no versions GET in the backend log, the rail still open on the
       builtin after 20 s. Opening the row again is harmless when the first click did land, since
       a click on the open report only folds the rail. */
    await expect(async () => {
      if (!(await merchants.first().isVisible())) {
        await page.locator('[data-library-section="templates"]').click();
        await row.locator("[data-template-select]").click();
      }
      await expect(merchants.first()).toBeVisible({ timeout: 8_000 });
    }).toPass({ timeout: 30_000 });
    await expect(merchants.locator('td[data-numeric="true"]').first()).toBeVisible({
      timeout: 30_000,
    });

    // H1 — one left line: the mark, the bar under it and the rail under that. The mark's INK,
    // not its link: the link carries a 4px hit area around the lockup (`-m-1 p-1`).
    const leftOf = async (selector: string) => {
      const box = await page.locator(selector).first().boundingBox();
      return box ? Math.round(box.x * 10) / 10 : Number.NaN;
    };
    const markX = await leftOf('header a[href="/"] > *');
    const barX = await leftOf("[data-report-bar]");
    const railX = await leftOf("aside[data-builder-lane]");
    // THE BODY'S WIDTH, not the window's: `scrollbar-gutter: stable` on the root keeps a gutter
    // the body is laid out without (1310 of 1320 here), and the column centres in the body.
    const column = await page.evaluate(() => document.body.clientWidth);
    const lineX = (column - 1300) / 2 + 26;
    record(
      "H1",
      "§2 #11 · tekeningen #136",
      `mark x=${markX} · bar x=${barX} · rail x=${railX} (window 1320, body ${column} wide beside the scrollbar gutter)`,
      `all three at x=${lineX} — (${column} − 1300) / 2 + 26; her 36 is the same line at 1320 with no gutter`,
      [markX, barX, railX].every((x) => Math.abs(x - lineX) <= 0.5),
    );

    // H5 — nothing on the sheet under 10.5px: the smallest computed font-size of any element
    // that carries text inside a sheet, SVG text included.
    const smallest = await page.evaluate(() => {
      let min = { px: Number.POSITIVE_INFINITY, what: "" };
      for (const sheet of document.querySelectorAll("[data-paper-page]")) {
        for (const el of sheet.querySelectorAll("*")) {
          const hasText = Array.from(el.childNodes).some(
            (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? "").trim() !== "",
          );
          if (!hasText) continue;
          const style = getComputedStyle(el);
          if (style.display === "none" || style.visibility === "hidden") continue;
          if (el.getClientRects().length === 0) continue;
          const px = Number.parseFloat(style.fontSize);
          if (px < min.px) {
            const text = (el.textContent ?? "").trim().slice(0, 30);
            min = { px, what: `<${el.tagName.toLowerCase()}> "${text}"` };
          }
        }
      }
      return min;
    });
    record(
      "H5",
      "PROMPT #91 · TOETS P2",
      `smallest text on a sheet: ${smallest.px}px (${smallest.what})`,
      "≥ 10.5px for everything inside [data-paper-page]",
      smallest.px >= 10.5,
    );

    // H7 — the amount column reserves the width of its largest value: no numeric cell overflows,
    // and the seven-digit figure stands whole.
    const numeric = await page.evaluate(
      (digits) => {
        const cells = Array.from(
          document.querySelectorAll('[data-widget-id="m4"] td[data-numeric="true"]'),
        ).map((td) => ({
          text: (td.textContent ?? "").trim(),
          overflows: td.scrollWidth > td.clientWidth,
          width: Math.round(td.clientWidth),
        }));
        const seven = cells.find((c) => c.text.replace(/\D/g, "").includes(digits));
        return {
          count: cells.length,
          overflowing: cells.filter((c) => c.overflows).map((c) => c.text),
          seven: seven ?? null,
          widths: [...new Set(cells.map((c) => c.width))],
        };
      },
      digitsOf(String(SEVEN_DIGITS)),
    );
    record(
      "H7",
      "tekeningen #140",
      `${numeric.count} numeric cells, ${numeric.overflowing.length} overflowing${numeric.overflowing.length ? ` (${numeric.overflowing.join(", ")})` : ""}; seven-digit cell ${numeric.seven ? `"${numeric.seven.text}" at ${numeric.seven.width}px` : "ABSENT"}; column widths ${numeric.widths.join("/")}px`,
      "no numeric cell wider than its box (scrollWidth ≤ clientWidth), the seven-digit figure on the paper whole",
      numeric.count > 0 && numeric.overflowing.length === 0 && numeric.seven !== null,
    );

    // H9 — a renamed and a merged category come through: rename A and refresh; then re-file A's
    // rows into B, delete A, refresh again. There is no merge endpoint, so a merge IS a re-file
    // and a delete — the same two acts the categories screen performs.
    const categoryTable = () =>
      page.evaluate(() =>
        Array.from(document.querySelectorAll('[data-widget-id="m3"] tbody tr')).map((tr) =>
          Array.from(tr.querySelectorAll("td")).map((td) => (td.textContent ?? "").trim()),
        ),
      );
    const refresh = async () => {
      const [res] = await Promise.all([
        page.waitForResponse(
          (r) => r.url().includes("/reports/preview") && r.request().method() === "POST",
          { timeout: 30_000 },
        ),
        page.getByRole("button", { name: /^update$|^bijwerken$/i }).click(),
      ]);
      expect(res.ok(), `refresh: ${res.status()}`).toBeTruthy();
    };
    const beforeRename = (await categoryTable()).find((cells) =>
      cells.includes(MEASURE_CATEGORY_A.name),
    );
    const renamed = await page.request.patch(`/api/v1/categories/${MEASURE_CATEGORY_A.id}`, {
      headers,
      data: { name: named.renamedA },
    });
    expect(renamed.ok(), `rename: ${renamed.status()} ${await renamed.text()}`).toBeTruthy();
    await refresh();
    await expect
      .poll(async () => (await categoryTable()).flat().join(" | "), { timeout: 15_000 })
      .toContain(named.renamedA);
    const afterRename = (await categoryTable()).find((cells) => cells.includes(named.renamedA));

    const ledger = await page.request.get("/api/v1/transactions", {
      params: { account_id: accountId, page_size: 200 },
    });
    expect(ledger.ok()).toBeTruthy();
    const { items } = (await ledger.json()) as {
      items: Array<{ id: string; category_id: string | null }>;
    };
    const inA = items.filter((t) => t.category_id === MEASURE_CATEGORY_A.id);
    expect(inA.length, "the seed put three rows in category A").toBe(3);
    for (const t of inA) {
      const moved = await page.request.patch(`/api/v1/transactions/${t.id}`, {
        headers,
        data: { category_id: MEASURE_CATEGORY_B.id },
      });
      expect(moved.ok(), `re-file: ${moved.status()} ${await moved.text()}`).toBeTruthy();
    }
    const removed = await page.request.delete(`/api/v1/categories/${MEASURE_CATEGORY_A.id}`, {
      headers,
      params: { hard: "true" },
    });
    expect(removed.status(), `delete A: ${removed.status()} ${await removed.text()}`).toBe(204);
    await refresh();
    await expect
      .poll(async () => (await categoryTable()).flat().join(" | "), { timeout: 15_000 })
      .not.toContain(named.renamedA);
    const afterMerge = (await categoryTable()).find((cells) =>
      cells.includes(MEASURE_CATEGORY_B.name),
    );
    const amountIn = (cells: string[] | undefined) =>
      cells ? (cells.map(digitsOf).find((d) => d.length > 0) ?? "") : "";
    const expectedA = digitsOf(CATEGORY_A_BEFORE_REFILE.toFixed(2));
    const expectedB = digitsOf(CATEGORY_B_AFTER_REFILE.toFixed(2));
    record(
      "H9",
      "tekeningen #142",
      `before: ${beforeRename ? beforeRename.join(" ") : "no row for A"}; after rename: ${afterRename ? afterRename.join(" ") : "no row"}; after re-file + delete: ${afterMerge ? afterMerge.join(" ") : "no row for B"}`,
      `the row follows the new name with A's ${CATEGORY_A_BEFORE_REFILE.toFixed(2)}; after the merge no row for A and B reads ${CATEGORY_B_AFTER_REFILE.toFixed(2)}`,
      amountIn(beforeRename) === expectedA &&
        amountIn(afterRename) === expectedA &&
        amountIn(afterMerge) === expectedB,
    );

    // H2 — the canvas scrolls along while a held drag rests at the window's edge. The block's
    // handle is picked up (six pixels arm the sensor), the pointer is parked eight pixels above
    // the bottom of the window, and the document's scroll position is read before and after.
    // HOVERED AT ITS CORNER, NOT CLICKED: a click selects the block and opens the floating
    // inspector, which stands over the handle at this width, and a hover over the chart itself
    // raises a control over the handle too — both measured as a drag that never began.
    await page.waitForLoadState("networkidle");
    // NOTHING SELECTED. A saved report opens with a block selected on this stack, and the
    // floating inspector (`Widget settings`) then stands over the handle: measured as a drag
    // that never began. Escape clears the selection (`onEscape` in the studio).
    await page.keyboard.press("Escape");
    await expect(
      page.getByRole("complementary", { name: /widget settings|widgetinstellingen/i }),
    ).toHaveCount(0);
    await page.evaluate(() => window.scrollTo(0, 0));
    const first = page.locator('[data-paper-stack] [data-widget-id="m1"]').first();
    await first.hover({ position: { x: 24, y: 24 } });
    const handle = first.locator('[aria-roledescription="sortable"]').first();
    const grip = await handle.boundingBox();
    expect(grip, "the block's drag handle has a box").not.toBeNull();
    const gripX = grip!.x + grip!.width / 2;
    const gripY = grip!.y + grip!.height / 2;
    // What the pointer will land on — recorded, so a covered handle reads as what it is.
    const underPointer = await page.evaluate(
      ({ x, y }) => {
        const el = document.elementFromPoint(x, y);
        const label = el?.closest("[aria-label]")?.getAttribute("aria-label") ?? "";
        return el ? `${el.tagName.toLowerCase()}${label ? ` "${label}"` : ""}` : "nothing";
      },
      { x: gripX, y: gripY },
    );
    const scrolled = () =>
      page.evaluate(() => ({
        window: Math.round(window.scrollY),
        main: Math.round(document.querySelector("main")?.scrollTop ?? 0),
        height: document.documentElement.scrollHeight,
      }));
    await page.mouse.move(gripX, gripY);
    await page.mouse.down();
    await page.mouse.move(gripX + 14, gripY + 14, { steps: 6 });
    const dragLive = (await handle.getAttribute("aria-pressed")) === "true";
    const beforeDrag = await scrolled();
    await page.mouse.move(gripX + 14, 892, { steps: 12 });
    await page.waitForTimeout(1200);
    const duringDrag = await scrolled();
    await page.keyboard.press("Escape");
    await page.mouse.up();
    const movedBy = Math.max(
      duringDrag.window - beforeDrag.window,
      duringDrag.main - beforeDrag.main,
    );
    record(
      "H2",
      "§6 #78",
      `drag ${dragLive ? "live" : "NOT live"} (pointer on ${underPointer} at ${Math.round(gripX)},${Math.round(gripY)}); scroll before ${beforeDrag.window}/${beforeDrag.main}px, after 1.2s at the edge ${duringDrag.window}/${duringDrag.main}px (window/main; document ${beforeDrag.height}px tall)`,
      "the drag is live and the scroll position grows while it rests at the edge",
      dragLive && movedBy > 0,
    );

    // H3 — `Saved · hh:mm` within a second of an edit on a saved report: a note is added, and an
    // observer on the bar's save state stamps every transition it sees.
    await page.locator('[data-library-section="blocks"]').click();
    await expect(page.locator('[data-add-widget="note"]').first()).toBeVisible();
    await page.evaluate(() => {
      const host = document.querySelector("[data-report-bar-savestate]");
      const states: Array<{ state: string; at: number }> = [];
      (window as unknown as { __saveStates: typeof states }).__saveStates = states;
      if (!host) return;
      new MutationObserver(() => {
        const state = host.querySelector("[data-save-state]")?.getAttribute("data-save-state");
        const last = states[states.length - 1];
        if (state && (!last || last.state !== state)) states.push({ state, at: performance.now() });
      }).observe(host, { subtree: true, childList: true, attributes: true, characterData: true });
    });
    // THE EDIT IS STAMPED IN THE PAGE, on the button's own click event: a stamp taken before
    // the automation's click counts the automation's scroll-and-settle as the app's delay.
    await page.evaluate(() => {
      const button = document.querySelector('[data-add-widget="note"]');
      button?.addEventListener(
        "click",
        () => {
          (window as unknown as { __editedAt: number }).__editedAt = performance.now();
        },
        { once: true, capture: true },
      );
    });
    await page.locator('[data-add-widget="note"]').first().click();
    const editedAt = await page.evaluate(
      () => (window as unknown as { __editedAt: number }).__editedAt,
    );
    await expect
      .poll(
        () =>
          page.evaluate(() => {
            const states = (window as unknown as { __saveStates: Array<{ state: string }> })
              .__saveStates;
            const saving = states.findIndex((s) => s.state === "saving");
            return saving >= 0 && states.slice(saving).some((s) => s.state === "saved");
          }),
        { timeout: 10_000 },
      )
      .toBeTruthy();
    const transitions = await page.evaluate(
      () =>
        (window as unknown as { __saveStates: Array<{ state: string; at: number }> }).__saveStates,
    );
    const savingIndex = transitions.findIndex((s) => s.state === "saving");
    const sentAfter = Math.round(transitions[savingIndex]!.at - editedAt);
    const savedAfter = Math.round(
      transitions.slice(savingIndex).find((s) => s.state === "saved")!.at - editedAt,
    );
    /* TWO NUMBERS, ONE ASSERTION. Her §19 puts the save 800ms after the edit. That is the debounce,
       and the debounce is the app's own clock: the save cannot be sent before its timer, so
       `≥ 800ms` holds on any box and fails the moment the debounce is gone. A save sent on every
       keystroke measures 20ms.
       WHAT SITS ON TOP OF THE 800 BELONGS TO THE BOX: one render of the new block and the observer
       that stamps it. A ceiling here measured the box, not the app: 1000ms gave 1022, 1031 and
       1101ms on one GitHub runner against 938ms on a quiet box, the same tree, and raised to 1600ms
       it still went red on 5 of 31 runs (1711ms) with nothing touching the builder. THE TIMER'S
       OWN UPPER BOUND IS PROVEN WHERE TIME IS NOT THE BOX'S: `use-report-autosave.test.ts` holds it
       at exactly 800ms on a fake clock, and that a save is not put off by a render that changed
       nothing. Here the wait above still fails a save that never comes.
       Her §29 says `Bewaard · hh:mm` stands within a second. That adds the server's round: 958ms
       and 1009ms on a quiet run, 3925ms with four Playwright workers and `vitest --coverage`
       beside it (#1150), green on the retry. It stays recorded and asserted nowhere. */
    record(
      "H3",
      "§29 #91",
      `sent ${sentAfter}ms and saved ${savedAfter}ms after the edit (${transitions.map((s) => `${s.state}@${Math.round(s.at - editedAt)}ms`).join(" → ")})`,
      "the save sent no sooner than her 800ms debounce (the debounce is the app's clock, its exact length is held on a fake clock in use-report-autosave.test.ts); the render on top of it and the server's round are observed, not budgeted (#1150)",
      sentAfter >= 800,
    );

    // H4 — a table's column heads do not move at a page break: the exported PDF is read with
    // pdftotext's boxes, and every page that carries the merchants table's head has the heads
    // at the same x.
    // The heads' WORDS: a figure column's head also carries its widest value on a zero-height,
    // aria-hidden line (the column's reserve), and that figure is not the head's name.
    const heads = await page.evaluate(() =>
      Array.from(document.querySelectorAll('[data-widget-id="m4"] thead th'))
        .map((th) =>
          Array.from(th.childNodes)
            .filter(
              (node) =>
                !(node instanceof HTMLElement && node.getAttribute("aria-hidden") === "true"),
            )
            .map((node) => node.textContent ?? "")
            .join("")
            .trim(),
        )
        .filter(Boolean),
    );
    await page.evaluate(() => window.scrollTo(0, 0));
    await page
      .locator('[data-report-bar-group="actions"] button', { hasText: /PDF/ })
      .first()
      .click();
    const [pdfDownload] = await Promise.all([
      page.waitForEvent("download", { timeout: 60_000 }),
      page.locator("[data-export-save]").click(),
    ]);
    const chunks: Buffer[] = [];
    for await (const chunk of await pdfDownload.createReadStream()) chunks.push(chunk as Buffer);
    const pdf = Buffer.concat(chunks);
    const tokens = [...new Set(heads.map((h) => h.split(/\s+/)[0] ?? h))];
    const pages = pdfWordBoxes(pdf);
    if (!pages) {
      record(
        "H4",
        "TOETS #104",
        `NOT MEASURED: pdftotext could not read the ${pdf.length}-byte export (poppler-utils missing?)`,
        "the same x for every head on every page that carries it, on at least two pages",
        false,
      );
    } else {
      const found = headLines(pages, tokens);
      const drift = tokens.map((token) => {
        const xs = found.map((line) => line.xs[token]!);
        return { token, xs, spread: xs.length ? Math.max(...xs) - Math.min(...xs) : NaN };
      });
      record(
        "H4",
        "TOETS #104",
        `${pdf.length} bytes, ${pages.length} pages; head "${tokens.join(" · ")}" on page(s) ${found.map((l) => l.page).join(", ") || "none"}; x per head ${drift.map((d) => `${d.token}: ${d.xs.map((x) => x.toFixed(1)).join("/")}`).join(" · ")}`,
        "the same x for every head on every page that carries it, on at least two pages",
        found.length >= 2 && drift.every((d) => d.spread <= 0.5),
      );
    }

    const context = `${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC, commit ${
      process.env.GITHUB_SHA?.slice(0, 8) ??
      spawnSync("git", ["rev-parse", "--short", "HEAD"]).stdout?.toString("utf8").trim() ??
      "unknown"
    }, viewport 1320×900 on the isolated stack`;
    const out = writeMeasurementTable(rows, context);
    const failed = rows
      .filter((r) => !r.ok)
      .map((r) => `${r.id}: ${r.measured} — expected ${r.expected}`);
    expect(failed, `measurement table written to ${out}`).toEqual([]);
  });
});
