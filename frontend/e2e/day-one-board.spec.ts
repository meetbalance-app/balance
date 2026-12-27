import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

import { test, expect, type APIRequestContext, type Page } from "@playwright/test";

import nl from "../src/lib/i18n/messages/nl.json";
import { RUN_TAG, amsterdamToday, csrfHeaders, deleteAccount, rowsOf } from "./helpers/ledger";

/**
 * THE FULL BOARD ON DAY ONE (#1687), measured rather than read off the code.
 *
 * #1538 re-measured the board on a fresh instance and could not measure six lines: the board stood
 * at rest because a preference on the server said so, and the categoriser had not run over the
 * seed. It derived those six from the code and asked for them to be measured before anyone built
 * on them. This spec is that measurement, and it stays as the regression for the floors it led to:
 *
 *   1. Uitgavenpatroon, full board: a weekday histogram drawn from three days.
 *   2. Geldstroom, full board: the reading line and the drawer's sentence. RECORDED, NOT ASSERTED.
 *   3. Vermogen, full board at 1440: "± Assets − liabilities € 0" in the wide column.
 *   4. Phone, hero tab Net worth: "+€ 0 vs. last month".
 *   5. Phone, Reports › Cash flow: positive and negative months and an average net per month.
 *   6. Phone, Category trends: the months before the ledger drawn as measured zeros.
 *
 * WHY LINE 2 IS ONLY RECORDED. #1538 expected the dominant reading on the uncategorised heap, and
 * that came from a seed nothing had filed. With the categoriser run, this ledger cannot produce it
 * on any date: on the 1st of a month income covers what that day holds, so the reading is the
 * covered one; on the 2nd the heap is € 28,50 of € 91,29 and from the 3rd € 28,50 of € 156,90,
 * both under the reading's half. A check that cannot fail would stand here as a regression it is
 * not. The drawer's sentence of nought posts is not a defect to hold absent either: her v4.8 ruling
 * keeps the row's sentence, and this ledger shows it on the 1st of a month. Whether Uncategorised
 * may be "one post", and whether a count of nought keeps its sentence, are hers; the table carries
 * what the card said so she can decide, and the last test holds lines 1 and 3 to 6.
 *
 * THE LEDGER IS #1538'S: one current account, five payments of € 156,90 and one income of € 75
 * over three days ending today, in Dutch, with the board at rest switched off ON THE SERVER (the
 * server's value wins over the browser's, which is how #1538 missed it). Every payee but one is
 * one a shipped rule files, so the categoriser has something to do and one row stays uncategorised.
 *
 * THE ACCOUNT HAS TO BE A LINKED ONE, and the API cannot make one. Every cashflow figure on the
 * board counts linked accounts only (`_dashboard_helpers._eb_account_ids`), and the stack's mock
 * bank (#1949) books rows of its own, not these, so the account is made and booked through the API
 * as a hand-kept one and then turned into a linked one with one UPDATE on the throwaway database:
 * `is_manual` off and the balance stated by the provider, what a first sync leaves. The UPDATE
 * refuses any database but the one
 * `scripts/e2e_local.sh` made for this run. The categoriser then runs through the API.
 *
 * IT RUNS ON ITS OWN, AND ONLY WHEN ASKED (`E2E_DAY_ONE=1`): a day-one board is a database holding
 * this ledger and nothing else, and the suite's other specs book rows of their own beside it on
 * four workers. Run it as
 *
 *   E2E_DAY_ONE=1 NEXT_DIST_DIR=.next bash scripts/e2e_local.sh e2e/day-one-board.spec.ts
 *
 * `DAY_ONE_SHOTS` names the directory for the screenshots and the measurement table (default
 * `test-results/day-one-board`). The table is written whether the lines are there or not; the
 * assertions are soft, so one line present does not stop the others being measured.
 */

const RUN = process.env.E2E_DAY_ONE === "1";
const SHOTS = process.env.DAY_ONE_SHOTS ?? path.join("test-results", "day-one-board");

/** The throwaway database `scripts/e2e_local.sh` exports, and only that one. */
const THROWAWAY_DB = /^sqlite\+aiosqlite:\/\/\/(\/.*\/balance-e2e-[A-Za-z0-9]+\/e2e\.db)$/;

/** #1538's ledger, by days before today. Every payee but the person is one the engine files. */
const ROWS = [
  {
    daysAgo: 2,
    amount: -62.41,
    counterparty_name: "Albert Heijn 1234",
    description: "Betaalautomaat",
  }, // allow-dutch: a Dutch bank's line
  { daysAgo: 2, amount: -3.2, counterparty_name: "GVB", description: "OV reis" }, // allow-dutch: a Dutch bank's line
  { daysAgo: 1, amount: -14.99, counterparty_name: "KPN", description: "Abonnement" }, // allow-dutch: a Dutch bank's line
  { daysAgo: 1, amount: -47.8, counterparty_name: "Zalando", description: "Bestelling" }, // allow-dutch: a Dutch bank's line
  { daysAgo: 0, amount: -28.5, counterparty_name: `M. Jansen ${RUN_TAG}`, description: "Tikkie" },
  { daysAgo: 0, amount: 75, counterparty_name: "Werkgever BV", description: "Salaris bijbaan" }, // allow-dutch: a Dutch bank's line
];
const OPENING = 2500;

const UNCATEGORISED_AMOUNT = ROWS[4]!.amount;

interface Line {
  id: number;
  line: string;
  where: string;
  /** Whether the last test holds the line absent; a record for the designer is not held. */
  asserted: boolean;
  /** The text on the screen that makes the line, or null when it is not there. */
  present: string | null;
}

let accountId: string | null = null;
let ledgerStart = "";
const measured: Line[] = [];
/** The wide Vermogen card's change line at 1440, which the phone's is held to (line 4). */
let desktopChange: string | null | undefined;

/** A change in net worth with the words after it, in any of the three forms the cards use. */
const CHANGE_WORDS = () =>
  new RegExp(
    [nl.kpi.vsLastMonth, nl.kpi.deltaSince, nl.kpi.afterEntry]
      .map((m) => pattern(m).source)
      .join("|"),
  );

/** The amount in a change line, as its digits (the words after it may carry a date). */
const changeDigits = (line: string | null) =>
  line ? (line.split(CHANGE_WORDS())[0] ?? "").replace(/[^0-9]/g, "") || null : null;

function shiftDays(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** A Dutch message with `{name}` holes, as a pattern for the text it renders. */
function pattern(message: string, holes: Record<string, string> = {}): RegExp {
  const escaped = message.replace(/[.*+?^$()|[\]\\]/g, "\\$&");
  return new RegExp(escaped.replace(/\{(\w+)\}/g, (_, name: string) => holes[name] ?? "(.+?)"));
}

/** One statement on the throwaway database `scripts/e2e_local.sh` made, and on no other. */
function onThrowawayDb(sql: string, ...params: (string | number)[]): number {
  const match = THROWAWAY_DB.exec(process.env.DATABASE_URL ?? "");
  if (!match) {
    throw new Error(
      "DATABASE_URL does not name the throwaway database scripts/e2e_local.sh makes; refusing to write",
    );
  }
  const db = new DatabaseSync(match[1]!);
  try {
    db.exec("PRAGMA busy_timeout = 10000");
    return Number(db.prepare(sql).run(...params).changes);
  } finally {
    db.close();
  }
}

/** Turn the hand-kept account into a linked one: what a first sync leaves. */
function linkTheAccount(id: string, today: string): void {
  const changed = onThrowawayDb(
    `UPDATE accounts SET is_manual = 0, balance_source = 'provider', balance_as_of = ?,
       last_synced = ?, manual_account_kind = 'checking', account_kind_source = 'bank'
     WHERE id = ?`,
    today,
    new Date().toISOString().replace("T", " ").slice(0, 19),
    id,
  );
  expect(changed, "the seeded account became a linked one").toBe(1);
}

/** And back, so the delete takes its rows: a linked account is only hidden (`accounts.py`). */
function unlinkTheAccount(id: string): void {
  onThrowawayDb("UPDATE accounts SET is_manual = 1 WHERE id = ?", id);
}

async function putPreference(request: APIRequestContext, key: string, value: string) {
  const res = await request.put(`/api/v1/preferences/${key}`, {
    headers: await csrfHeaders(request),
    data: { value },
  });
  expect(res.ok(), `preference ${key}: ${res.status()} ${await res.text()}`).toBeTruthy();
}

/** The mirror the first frame paints from, so the page does not flash English or Zen first. */
async function mirrorPreferences(page: Page, theme: "light" | "dark"): Promise<void> {
  await page.addInitScript(
    ([t]) => {
      try {
        window.localStorage.setItem("balance.locale", "nl");
        window.localStorage.setItem("balance.dashboard.rest", "0");
        window.localStorage.setItem("balance-theme", t);
      } catch {
        // Storage blocked: the server's preferences still arrive a moment later.
      }
    },
    [theme] as [string],
  );
  await page.emulateMedia({ colorScheme: theme });
}

/**
 * Until no API request has been in flight for a while: every figure these lines read has arrived.
 * Reading before that would measure a card that has not drawn yet, and an absent line on a card
 * still waiting for its figures is an assertion that cannot fail.
 */
async function apiIdle(page: Page, quietMs = 1200, timeoutMs = 30_000): Promise<void> {
  const pending = new Set<unknown>();
  let last = Date.now();
  const isApi = (url: string) => url.includes("/api/v1/");
  const onStart = (r: { url(): string }) => {
    if (!isApi(r.url())) return;
    pending.add(r);
    last = Date.now();
  };
  const onEnd = (r: { url(): string }) => {
    if (!pending.delete(r)) return;
    last = Date.now();
  };
  page.on("request", onStart);
  page.on("requestfinished", onEnd);
  page.on("requestfailed", onEnd);
  try {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      if (pending.size === 0 && Date.now() - last >= quietMs) return;
      await page.waitForTimeout(150);
    }
  } finally {
    page.off("request", onStart);
    page.off("requestfinished", onEnd);
    page.off("requestfailed", onEnd);
  }
}

function record(line: Line): void {
  const i = measured.findIndex((m) => m.id === line.id && m.where === line.where);
  if (i >= 0) measured[i] = line;
  else measured.push(line);
}

function writeTable(): string {
  mkdirSync(SHOTS, { recursive: true });
  const rows = [...measured].sort((a, b) => a.id - b.id || a.where.localeCompare(b.where));
  const md = [
    `# Day-one board, ${amsterdamToday()} (ledger from ${ledgerStart})`,
    "",
    "| # | line | where | held absent | on the screen |",
    "|---|---|---|---|---|",
    ...rows.map(
      (r) =>
        `| ${r.id} | ${r.line} | ${r.where} | ${r.asserted ? "yes" : "no, a record"} | ${r.present === null ? "absent" : r.present.replace(/\\/g, "\\\\").replace(/\|/g, "\\|").replace(/\n/g, " / ")} |`,
    ),
    "",
  ].join("\n");
  const out = path.join(SHOTS, "measurement.md");
  writeFileSync(out, md);
  writeFileSync(path.join(SHOTS, "measurement.json"), JSON.stringify(rows, null, 2));
  return out;
}

test.describe("the full board on day one (#1687)", () => {
  test.skip(!RUN, "a day-one board needs a database holding this ledger alone: E2E_DAY_ONE=1");
  test.describe.configure({ mode: "serial", timeout: 120_000 });

  test.beforeAll(async ({ request }) => {
    const headers = await csrfHeaders(request);
    const accounts = (await (await request.get("/api/v1/accounts")).json()) as unknown[];
    expect(accounts, "day one starts from a database with no account").toEqual([]);

    const today = amsterdamToday();
    ledgerStart = shiftDays(today, -2);
    const created = await request.post("/api/v1/accounts", {
      headers,
      data: {
        iban: `E2EDAYONE${RUN_TAG.toUpperCase()}`,
        name: "Betaalrekening", // allow-dutch: the account's own name on a Dutch board
        balance: OPENING,
        balance_as_of: shiftDays(today, -3),
        currency: "EUR",
        account_kind: "checking",
      },
      params: { force: "true" },
    });
    expect(created.ok(), `account: ${created.status()} ${await created.text()}`).toBeTruthy();
    accountId = ((await created.json()) as { id: string }).id;
    for (const row of ROWS) {
      const res = await request.post("/api/v1/transactions/manual", {
        headers,
        data: {
          account_id: accountId,
          booking_date: shiftDays(today, -row.daysAgo),
          amount: row.amount,
          counterparty_name: row.counterparty_name,
          description: row.description,
        },
      });
      expect(res.ok(), `row: ${res.status()} ${await res.text()}`).toBeTruthy();
    }
    linkTheAccount(accountId, today);
    const sorted = await request.post("/api/v1/sync/recategorize", { headers });
    expect(sorted.ok(), `categoriser: ${sorted.status()} ${await sorted.text()}`).toBeTruthy();

    // The ledger as the board will read it: five of six rows filed, the person's row waiting.
    const rows = await rowsOf(request, accountId);
    expect(rows).toHaveLength(ROWS.length);
    const waiting = rows.filter(
      (r) => r.category_id === null || r.category_id === "cat_uncategorized",
    );
    expect(waiting.length, "exactly one row stays uncategorised").toBe(1);
    const listed = (await (await request.get("/api/v1/accounts")).json()) as Array<{
      id: string;
      is_manual: boolean;
      balance: number;
    }>;
    expect(listed.map((a) => [a.id, a.is_manual])).toEqual([[accountId, false]]);

    await putPreference(request, "locale", "nl");
    await putPreference(request, "dashboard.rest", "0");
  });

  test.afterAll(async ({ request }) => {
    writeTable();
    const headers = await csrfHeaders(request);
    for (const key of ["locale", "dashboard.rest", "theme"]) {
      await request.delete(`/api/v1/preferences/${key}`, { headers });
    }
    if (accountId) {
      unlinkTheAccount(accountId);
      await deleteAccount(request, headers, accountId);
    }
  });

  for (const theme of ["light", "dark"] as const) {
    test(`1440, ${theme}: Uitgavenpatroon, Geldstroom and the wide Vermogen column`, async ({
      page,
      request,
    }) => {
      await putPreference(request, "theme", theme);
      await mirrorPreferences(page, theme);
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.goto("/");
      await expect(page.locator("main #cashflow")).toBeVisible({ timeout: 20_000 });
      await apiIdle(page);
      // The board is full: nothing on it carries the rest marker.
      expect(await page.locator('[data-rest="on"]').count(), "the board is not at rest").toBe(0);
      // The cards have drawn their figures, so an absent line is absent and not still loading.
      await expect(page.locator("#cashflow")).toContainText("€", { timeout: 15_000 });
      await expect(page.locator("#spend-pulse")).toContainText("€", { timeout: 15_000 });
      const accountsLeg = page.getByText(nl.kpi.legAccounts).filter({ visible: true });
      await expect(accountsLeg.first()).toBeVisible({ timeout: 15_000 });
      await page.screenshot({ path: path.join(SHOTS, `board-1440-${theme}.png`), fullPage: true });

      // The desktop's own change line, which line 4 holds the phone to.
      const changeLines = page
        .locator(".card-stone p")
        .filter({ visible: true })
        .filter({ hasText: CHANGE_WORDS() });
      desktopChange = (await changeLines.count())
        ? ((await changeLines.first().textContent()) ?? "").trim()
        : null;

      // 1 — the weekday histogram: its own label, under the strip.
      const histogram = page
        .locator("#spend-pulse")
        .getByText(nl.spendPulse.perWeekday, { exact: true })
        .filter({ visible: true });
      const histogramText = (await histogram.count())
        ? ((await histogram.first().locator("xpath=..").textContent()) ?? "").trim()
        : null;
      record({
        id: 1,
        asserted: true,
        line: "Uitgavenpatroon: weekday histogram",
        where: `1440 ${theme}`,
        present: histogramText,
      });

      // 2 — Geldstroom: the dominant reading on the uncategorised heap, and a drawer sentence of
      // nought posts at € 0. Recorded for the designer, not held absent (the header says why).
      const cashflow = (await page.locator("#cashflow").innerText())
        .split("\n")
        .map((s) => s.trim());
      const dominant = cashflow.find((s) => pattern(nl.moneyFlow.readingDominant).test(s)) ?? null;
      // The heap is the person's row alone (booked today, so inside every period holding today):
      // the dominant sentence is about it when its amount is that row's.
      // The sentence prints whole euros ("row"), so the heap is matched exact or rounded.
      const heap = [
        Math.abs(UNCATEGORISED_AMOUNT).toFixed(2),
        String(Math.round(Math.abs(UNCATEGORISED_AMOUNT))),
      ].map((a) => a.replace(/\D/g, ""));
      const dominantAmount = dominant
        ? (pattern(nl.moneyFlow.readingDominant).exec(dominant)?.[1] ?? "").replace(/\D/g, "")
        : null;
      const noughtPosts =
        cashflow.find((s) => pattern(nl.moneyFlow.drawerTrigger, { count: "0" }).test(s)) ?? null;
      record({
        id: 2,
        asserted: false,
        line: "Geldstroom: 'one post' on the uncategorised heap",
        where: `1440 ${theme}`,
        present: dominant && dominantAmount && heap.includes(dominantAmount) ? dominant : null,
      });
      record({
        id: 2.1,
        asserted: false,
        line: "Geldstroom: reading line (as measured)",
        where: `1440 ${theme}`,
        present: dominant,
      });
      record({
        id: 2.2,
        asserted: false,
        line: "Geldstroom: drawer sentence of nought posts",
        where: `1440 ${theme}`,
        present: noughtPosts,
      });

      // 3 — the wide column's third leg: an amount where nothing was recorded.
      const ownedLeg = page
        .getByText(nl.kpi.legOwnedMinusOwed, { exact: false })
        .filter({ visible: true });
      await expect(ownedLeg.first()).toBeVisible();
      const ownedRow = ((await ownedLeg.first().locator("xpath=..").textContent()) ?? "").trim();
      record({
        id: 3,
        asserted: true,
        line: "Vermogen: '± Bezittingen − schulden € 0' in the wide column",
        where: `1440 ${theme}`,
        present: ownedRow.includes(nl.kpi.legRecordThem) ? null : ownedRow,
      });
    });
  }

  test("390 phone: the hero's Vermogen tab, Rapporten › Kasstroom, Trends per categorie", async ({
    page,
    request,
  }) => {
    await putPreference(request, "theme", "light");
    await mirrorPreferences(page, "light");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await expect(page.getByRole("button", { name: nl.mobile.heroWealth, exact: true })).toBeVisible(
      {
        timeout: 20_000,
      },
    );
    await apiIdle(page);

    // 4 — the hero's Vermogen tab: a change "vs. last month" from a ledger three days old.
    await page.getByRole("button", { name: nl.mobile.heroWealth, exact: true }).click();
    const sinceOrMonth = CHANGE_WORDS();
    const hero = page
      .getByRole("button", { name: nl.mobile.heroSpend, exact: true })
      .locator("xpath=../..");
    await expect(hero).toContainText("€", { timeout: 15_000 });
    await apiIdle(page);
    const heroLines = (await hero.innerText()).split("\n").map((s) => s.trim());
    const deltaLine = heroLines.find((s) => sinceOrMonth.test(s)) ?? null;
    /* The line is there when the phone says more than the desktop does about the same figures: a
       change of nought (the desktop draws none), a change where the desktop has none, another
       amount, or "vs. last month" where the desktop says something was added. */
    expect(desktopChange, "the 1440 run measured the desktop's change line first").not.toBe(
      undefined,
    );
    const phoneDigits = changeDigits(deltaLine);
    const overclaim =
      deltaLine !== null &&
      (/^0+$/.test(phoneDigits ?? "") ||
        desktopChange === null ||
        phoneDigits !== changeDigits(desktopChange ?? null) ||
        (deltaLine.includes(nl.kpi.vsLastMonth) && !!desktopChange?.includes(nl.kpi.afterEntry)));
    record({
      id: 4,
      asserted: true,
      line: "Telefoon, tab Vermogen: a change the desktop does not state",
      where: "390",
      present: overclaim ? `${deltaLine} (desktop: ${desktopChange ?? "no line"})` : null,
    });
    record({
      id: 4.1,
      asserted: false,
      line: "Telefoon, tab Vermogen: change line (as measured)",
      where: "390",
      present: deltaLine,
    });
    await page.screenshot({ path: path.join(SHOTS, "phone-hero-vermogen.png"), fullPage: true });

    // 6 — "Trends per categorie": a filled cell before the ledger's month is a measured zero.
    const trendTitle = page.getByText(nl.mobile.categoryTrendTitle, { exact: true });
    await expect(trendTitle).toBeVisible({ timeout: 15_000 });
    const trendCard = trendTitle.locator("xpath=ancestor::div[contains(@class,'p-5')][1]");
    await trendCard.scrollIntoViewIfNeeded();
    const firstMonth = Number(ledgerStart.slice(5, 7)) - 1; // 0 = January
    const sameYear = ledgerStart.slice(0, 4) === amsterdamToday().slice(0, 4);
    const before: string[] = [];
    const rowsOfCells = trendCard.locator("div.grid:has(> div.h-\\[16px\\])");
    for (let r = 0; r < (await rowsOfCells.count()); r += 1) {
      const row = rowsOfCells.nth(r);
      const name = ((await row.locator("span").first().textContent()) ?? "").trim();
      const titles = await row
        .locator(":scope > div.h-\\[16px\\]")
        .evaluateAll((cells) => cells.map((c) => c.getAttribute("title")));
      const zeros = sameYear ? titles.slice(0, firstMonth).filter((t) => t === "").length : 0;
      if (zeros > 0)
        before.push(
          `${name}: ${zeros} of ${firstMonth} months before the ledger drawn as measured nought`,
        );
    }
    record({
      id: 6,
      asserted: true,
      line: "Telefoon, Trends per categorie: months before the ledger as measured zeros",
      where: "390",
      present: before.length ? before.join("; ") : null,
    });
    await trendCard.screenshot({ path: path.join(SHOTS, "phone-category-trends.png") });

    // 5 — Rapporten › Kasstroom: months counted and averaged from part of a month.
    await page.goto("/insights");
    const cashflowTab = page.getByRole("button", { name: nl.mobile.tab.cashflow, exact: true });
    await expect(cashflowTab).toBeVisible({ timeout: 20_000 });
    await apiIdle(page);
    await cashflowTab.click();
    await apiIdle(page);
    const tile = (label: string) => page.getByText(label, { exact: true }).locator("xpath=..");
    await expect(tile(nl.mobile.cfAvgNet)).toBeVisible({ timeout: 15_000 });
    const values: string[] = [];
    for (const label of [nl.mobile.cfPositive, nl.mobile.cfNegative, nl.mobile.cfAvgNet]) {
      const text = ((await tile(label).textContent()) ?? "").replace(label, "").trim();
      values.push(`${label} ${text}`);
    }
    const counted = values.some((v) => /\d/.test(v.split(" ").slice(-1)[0] ?? ""));
    record({
      id: 5,
      asserted: true,
      line: "Telefoon, Rapporten › Kasstroom: months and average net",
      where: "390",
      present: counted ? values.join(" · ") : null,
    });
    await page.screenshot({
      path: path.join(SHOTS, "phone-reports-kasstroom.png"),
      fullPage: true,
    });
  });

  test("no line shows on day one", async () => {
    const out = writeTable();
    // Lines 1 and 3 to 6 are held absent. Line 2 and the "as measured" rows are the record of what
    // stood there, for the designer: with this ledger line 2 could not fail (the header says why).
    const held = measured.filter((m) => m.asserted);
    for (const m of held.filter((h) => h.present !== null)) {
      expect.soft(m.present, `line ${m.id} (${m.where}) — ${m.line}; table in ${out}`).toBeNull();
    }
    // Two themes for lines 1 and 3, one phone for 4, 5 and 6: none of them went unmeasured.
    expect(held.map((m) => `${m.id} ${m.where}`).sort(), "every held line was measured").toEqual([
      "1 1440 dark",
      "1 1440 light",
      "3 1440 dark",
      "3 1440 light",
      "4 390",
      "5 390",
      "6 390",
    ]);
    expect(measured.length, "every line was measured").toBe(14);
  });
});
