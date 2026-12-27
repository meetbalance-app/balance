import { randomInt } from "node:crypto";

import { test, expect, type Page, type Route } from "@playwright/test";

import en from "../src/lib/i18n/messages/en.json";
import type { TransactionRead } from "../src/lib/types";
import {
  RUN_TAG,
  addManualRow,
  amsterdamToday,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
} from "./helpers/ledger";

/**
 * EVERY MAIN PAGE AGAINST A SERVER THAT ANSWERS BADLY (#1699). The vitest suite takes error paths
 * one component at a time, and the other specs route an answer only to give it the RIGHT shape.
 * Nothing measured what a whole page looks like when the server fails, answers nothing, or answers
 * something the types in `src/lib/types.ts` do not allow. Here every request under `/api/v1/` is
 * answered per scenario with `page.route`, and each page, on the desktop and in the phone shell at
 * 390 px, is held to five things:
 *
 *   1. the browser raises no `pageerror`;
 *   2. the screen is not white: after a failed read the page says so in its own sentence (or
 *      `error.tsx` does), and after an odd but successful one the page is drawn — never the
 *      app-wide `global-error.tsx`, which replaces the whole shell;
 *   3. a 401 lands on the sign-in screen (`onUnauthorized` in `src/lib/api.ts`);
 *   4. no text holds `NaN`, `undefined`, `null`, `[object Object]`, raw JSON or a stack trace;
 *   5. with a transaction list of 10,000 rows the page is usable within `USABLE_WITHIN_MS`.
 *
 * TWO READS PASS THROUGH UNTOUCHED: `/auth/status` and `/auth/me`. They decide whether the app is
 * signed in at all, and a failure there keeps the gate on its sign-in form before any page mounts
 * (`auth-gate.tsx`), so answering them badly would measure the gate eleven times over. With them
 * passing, the 401 scenario is a session that expired under an open page, which is the case
 * `onUnauthorized` exists for.
 *
 * WHAT FAILS NOW IS MARKED, NOT REPAIRED. A page that breaks a rule today carries `test.fail()`
 * with the title of the narrow issue proposed for it (`KNOWN_FAILURES`). Such a test is green
 * while the page stays broken and turns red the day the page is repaired, so the list cannot rot:
 * whoever repairs a page removes its line here in the same change.
 *
 * Service workers are blocked: a request the worker makes is not seen by `page.route`, so with the
 * worker running the scenarios would reach the real backend and measure nothing.
 */

test.describe.configure({ mode: "parallel", timeout: 120_000 });
test.use({ serviceWorkers: "block" });

type Surface = "desktop" | "phone";

interface Screen {
  surface: Surface;
  name: string;
  path: string;
  /** The page lists transaction rows itself, so a 10,000-row answer is drawn here. */
  rows?: boolean;
}

const DESKTOP: Screen[] = [
  { surface: "desktop", name: "dashboard", path: "/", rows: true },
  { surface: "desktop", name: "transactions", path: "/transactions", rows: true },
  { surface: "desktop", name: "budgets", path: "/budgets" },
  { surface: "desktop", name: "insights", path: "/insights" },
  { surface: "desktop", name: "reports", path: "/insights/builder" },
  { surface: "desktop", name: "settings", path: "/settings" },
];

/** The five routes the phone shell draws a screen of its own for (`mobile-shell.tsx`); on a phone
 *  `/insights` is the Reports screen. */
const PHONE: Screen[] = [
  { surface: "phone", name: "dashboard", path: "/" },
  { surface: "phone", name: "transactions", path: "/transactions", rows: true },
  { surface: "phone", name: "budgets", path: "/budgets" },
  { surface: "phone", name: "reports", path: "/insights" },
  { surface: "phone", name: "settings", path: "/settings" },
];

const SCENARIOS = [
  "500",
  "503",
  "401",
  "aborted",
  "slow",
  "empty",
  "null numbers",
  "wrong shape",
  "10,000 rows",
] as const;
type Scenario = (typeof SCENARIOS)[number];

/** The scenarios whose every read fails, after which the page owes the reader a sentence. */
const FAILED_READS = new Set<Scenario>(["500", "503", "aborted", "slow"]);

/**
 * From navigation to the first row on screen and a scroll answered, with 10,000 rows in the
 * answer; on a page that draws no rows, navigation and the scroll. Measured on the isolated stack
 * beside three other workers, 29 September 2026: the phone list ~2.4 s; the desktop table 15-27 s
 * over five runs, never a row within 8 s. Eight seconds sits well clear of both, so the load of a
 * gate run does not decide it.
 */
const USABLE_WITHIN_MS = 8_000;

/** THE BUDGET IS A MACHINE'S, so the 10,000-row scenario runs where the budget was set: the box's
 *  own gate. On a two-core CI runner the phone list measured 13 to 34 s against 8 (29 September
 *  2026), which says what the runner is, not what the page does. The skip reads GITHUB_ACTIONS,
 *  not CI: `scripts/e2e_local.sh` sets CI=1 too, so a skip on CI skipped the box's gate as well
 *  and the scenario ran nowhere (#1787). */
const ON_A_GITHUB_RUNNER = process.env.GITHUB_ACTIONS === "true";
const TEN_THOUSAND_OFF_IN_CI =
  "a 10,000-row budget measures the machine; it runs in the local gate";

const BULK_PAYEE = "Bulk payee";

/**
 * FAILING NOW, keyed by the test's own title, each with the title of the narrow issue proposed for
 * it, which its first console error or its screen points at. A page can break a rule for more than
 * one reason — the crash that lands first decides which one the screen shows — so a repair can move
 * a line here to another issue rather than delete it. Empty since #1792 repaired the last one, the
 * report builder's preview without a deadline.
 */
const KNOWN_FAILURES: Record<string, string> = {};

/** The two reads that decide whether the app is signed in (see the header). */
const PASS_THROUGH = new Set(["/api/v1/auth/status", "/api/v1/auth/me"]);

/** The page's own sentences for a failed read, and `error.tsx`'s heading and body. A page that
 *  says it in words of its own does so in an element with `role="alert"`, which counts too. */
const ERROR_SENTENCE = new RegExp(
  [en.common.loadError, en.common.loadErrorBody, en.transactions.loadFailed]
    .map((sentence) => sentence.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("|"),
);

/** `global-error.tsx` renders outside the i18n provider, so its sentence is English only. */
const GLOBAL_ERROR = "The app hit an unexpected error";

const BAD_TEXT: [string, RegExp][] = [
  ["NaN", /\bNaN\b/],
  ["undefined", /\bundefined\b/],
  ["null", /\bnull\b/],
  ["[object Object]", /\[object Object\]/],
  ["raw JSON", /[{[]\s*"[^"\n]+"\s*:/],
  ["a stack trace", /^\s*at .+:\d+:\d+\)?\s*$|Traceback \(most recent call last\)/m],
];

/** A valid Dutch IBAN of random digits: every worker seeds its own account, and a fixed IBAN
 *  shared by four workers answered 409 to three of them. */
function freshIban(): string {
  const bban = `ABNA${Array.from({ length: 10 }, () => randomInt(10)).join("")}`;
  const digits = `${bban}NL00`.replace(/[A-Z]/g, (letter) => String(letter.charCodeAt(0) - 55));
  let rest = 0;
  for (const digit of digits) rest = (rest * 10 + Number(digit)) % 97;
  return `NL${String(98 - rest).padStart(2, "0")}${bban}`;
}

/** Rows to put figures on the pages the scenarios then spoil: an account with a balance, and a
 *  payment in and out of it. Per worker, since the tests of this file run in parallel. */
let accountId: string | null = null;

test.beforeAll(async ({ request }) => {
  const headers = await csrfHeaders(request);
  accountId = await createManualAccount(request, headers, {
    iban: freshIban(),
    name: `Bad answers ${RUN_TAG}`,
    balance: 1234.56,
  });
  for (const [amount, name] of [
    [-42.5, `Grocer ${RUN_TAG}`],
    [2500, `Employer ${RUN_TAG}`],
  ] as const) {
    await addManualRow(request, headers, {
      account_id: accountId,
      amount,
      counterparty_name: name,
    });
  }
});

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

/** `TransactionRead` rows, all booked today; only the list endpoint is answered with them. */
function bulkRows(count: number): TransactionRead[] {
  const day = amsterdamToday();
  return Array.from({ length: count }, (_, i) => ({
    id: `bulk-${i}`,
    account_id: null,
    booking_date: day,
    value_date: day,
    amount: i % 2 ? -((i % 97) + 0.25) : (i % 53) + 0.5,
    currency: "EUR",
    counterparty_name: `${BULK_PAYEE} ${i}`,
    counterparty_iban: null,
    description: `Bulk row ${i}`,
    category_id: null,
    is_manual_override: false,
    is_internal_transfer: false,
    matched_transfer_id: null,
    notes: null,
    tags: null,
    splits: null,
    categorization_source: null,
    default_category_id: null,
    categorization_confidence: null,
    created_at: `${day}T08:00:00Z`,
    updated_at: `${day}T08:00:00Z`,
    import_source: "manual",
  }));
}

/** Every number in an answer turned to null: a superset of the fields `types.ts` calls a number,
 *  since a field typed `number | null` has to survive null anyway. */
function nullNumbers(value: unknown): unknown {
  if (typeof value === "number") return null;
  if (Array.isArray(value)) return value.map(nullNumbers);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, nullNumbers(v)]));
  }
  return value;
}

/** The reads the page makes, and how long since the last one began or ended. Nothing counts as
 *  quiet before the first read is answered: until then the auth gate's own screen is up, and a
 *  gate that took 1.5 s under load was once judged as the page. */
class Traffic {
  private inflight = 0;
  private asked = 0;
  private answered = 0;
  private last = Date.now();
  begin(): void {
    this.inflight++;
    this.asked++;
    this.last = Date.now();
  }
  /** How many reads the page has sent past the two that pass through. */
  readsAsked(): number {
    return this.asked;
  }
  end(): void {
    this.inflight--;
    this.answered++;
    this.last = Date.now();
  }
  quietFor(): number {
    return this.inflight > 0 || this.answered === 0 ? 0 : Date.now() - this.last;
  }
}

async function answer(
  route: Route,
  scenario: Scenario,
  traffic: Traffic,
  released: Promise<void>,
): Promise<void> {
  const url = new URL(route.request().url());
  if (PASS_THROUGH.has(url.pathname)) return route.fallback();
  traffic.begin();
  try {
    if (scenario === "500") {
      // What the server sends for an exception nothing caught: plain text, not JSON.
      await route.fulfill({
        status: 500,
        contentType: "text/plain",
        body: "Internal Server Error",
      });
    } else if (scenario === "503") {
      await route.fulfill({ status: 503, json: { detail: "Service Unavailable" } });
    } else if (scenario === "401") {
      await route.fulfill({ status: 401, json: { detail: "Not authenticated" } });
    } else if (scenario === "aborted") {
      await route.abort("connectionreset");
    } else if (scenario === "slow") {
      // An answer that does not come while the page is watched: past the client's own deadline
      // for a read (`READ_DEADLINE_MS` in `lib/read-deadline.ts`, fifteen seconds, and once more
      // a second later, #2087), after which the page owes its sentence. Released when the test ends.
      await released;
      await route.abort("timedout");
    } else if (scenario === "10,000 rows") {
      if (url.pathname === "/api/v1/transactions" && route.request().method() === "GET") {
        const items = bulkRows(10_000);
        await route.fulfill({
          json: { items, total: items.length, page: 1, page_size: items.length, pages: 1 },
        });
      } else {
        await route.fulfill({ response: await route.fetch() });
      }
    } else {
      // The server's own answer, reshaped: what the page reads is real apart from the one fault.
      const response = await route.fetch();
      const text = await response.text();
      let body: unknown;
      try {
        body = JSON.parse(text);
      } catch {
        body = undefined;
      }
      if (!response.ok() || body === undefined) {
        await route.fulfill({ response, body: text });
        return;
      }
      let next: unknown = body;
      if (scenario === "empty") {
        next = Array.isArray(body) ? [] : body && typeof body === "object" ? {} : body;
      } else if (scenario === "null numbers") {
        next = nullNumbers(body);
      } else if (scenario === "wrong shape") {
        // A list where an object belongs, and an object where a list belongs.
        next = Array.isArray(body)
          ? { items: body }
          : body && typeof body === "object"
            ? [body]
            : body;
      }
      await route.fulfill({ response, body: JSON.stringify(next) });
    }
  } catch {
    // The page closed with this read still open: nothing is left to answer.
  } finally {
    traffic.end();
  }
}

/** Open the page under the scenario and collect every rule it breaks. The waits are literals so
 *  `npm run e2e:budget` can add them up: 106 s together, of which one scenario meets at most 70 s
 *  (the first read, then the forty below), inside the 120 s this file configures. Ten seconds for the error sentence after reads that fail,
 *  because the report builder's took more than six beside three other workers; only a page that
 *  never shows one takes all ten. Forty after reads that never answer:
 *  the client gives one up after two deadlines of fifteen seconds and a second between (#2087). */
async function judge(page: Page, screen: Screen, scenario: Scenario): Promise<string[]> {
  const problems: string[] = [];
  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(`${error.name}: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
      consoleErrors.push(message.text());
    }
  });
  const traffic = new Traffic();
  let release = () => {};
  const released = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/v1/**", (route) => answer(route, scenario, traffic, released));

  const sentence = page
    .getByText(ERROR_SENTENCE)
    .or(page.locator('[role="alert"]').filter({ hasText: /\S/ }))
    .first();
  const main = page.locator("main").first();
  const seen = (wait: Promise<unknown>) =>
    wait.then(
      () => true,
      () => false,
    );

  try {
    const started = Date.now();
    await page.goto(screen.path);
    // THE CLOCKS START AT THE PAGE'S FIRST READ, NOT AT NAVIGATION (#2138). The page asks for
    // nothing until `/auth/status` and `/auth/me` have answered (since #2822 a start that holds no
    // signed-in answers shows the sign-in form meanwhile, but no page and no page read until the
    // status says signed in), and those two pass through to the one backend four workers share:
    // beside them they took up to 14 s (CI runs 42071531663 and
    // 42152525033, 5 and 6 November 2026), so a wait that started at `goto` measured the shared
    // backend, and a page that was about to say so was judged as saying nothing, or as white.
    // Thirty seconds is twice the slowest gate measured. Not for "10,000 rows", whose budget runs
    // from navigation by definition.
    if (scenario !== "10,000 rows") {
      const asked = await seen(
        expect
          .poll(() => traffic.readsAsked(), { timeout: 30_000, intervals: [100] })
          .toBeGreaterThan(0),
      );
      if (!asked) problems.push("no read past the sign-in check within 30 s of navigation");
    }
    // Until the page has asked nothing for 1.5 s: a card that fails late is judged too. A page
    // that never falls quiet is judged as it stands after ten seconds. Not for "slow", whose reads
    // never end.
    const settled =
      scenario === "slow"
        ? Promise.resolve(false)
        : seen(
            expect
              .poll(() => traffic.quietFor(), { timeout: 10_000, intervals: [250] })
              .toBeGreaterThanOrEqual(1_500),
          );

    if (scenario === "401") {
      const signIn = page.getByRole("heading", { name: en.auth.loginTitle, exact: true });
      if (!(await seen(signIn.waitFor({ timeout: 8_000 })))) {
        problems.push("no sign-in screen within 8 s of the first 401");
      }
    } else if (scenario === "slow") {
      if (!(await seen(sentence.waitFor({ timeout: 40_000 })))) {
        problems.push("no sentence after 40 s of reads that do not answer");
      }
    } else if (FAILED_READS.has(scenario)) {
      // THE SENTENCE, NOT THE QUIET. Falling quiet was once an early verdict here, and a box under
      // load ran 1.5 s of it between a failed read and the retry the client sends a second later:
      // a page that was about to say so was judged as saying nothing. Ten seconds holds every
      // retry and the render after it, and only a page that never says so ever takes all ten.
      if (!(await seen(sentence.waitFor({ timeout: 10_000 })))) {
        problems.push("no error sentence once every read had failed");
      }
    } else if (scenario === "10,000 rows") {
      if (screen.rows) {
        const firstRow = page.getByText(`${BULK_PAYEE} 0`, { exact: true }).first();
        if (!(await seen(firstRow.waitFor({ timeout: 8_000 })))) {
          problems.push("no row of the 10,000 on screen within 8 s");
        }
      }
      await page.mouse.move(200, 400);
      await page.mouse.wheel(0, 2_000);
      await page.evaluate(
        () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
      );
      const usable = Date.now() - started;
      if (usable > USABLE_WITHIN_MS) {
        problems.push(`usable after ${usable} ms with 10,000 rows (budget ${USABLE_WITHIN_MS} ms)`);
      }
    }

    await settled;

    const shown = await page.locator("body").innerText();
    if (shown.includes(GLOBAL_ERROR)) {
      problems.push("the app-wide error screen (global-error.tsx) replaced the page");
    } else if (scenario !== "401" && !((await main.count()) && (await main.innerText()).trim())) {
      // The sign-in screen has no `main`; the 401 is judged by the heading above instead.
      problems.push("a white screen");
    }
    for (const [what, pattern] of BAD_TEXT) {
      const hit = pattern.exec(shown);
      if (hit) {
        const around = shown.slice(Math.max(0, hit.index - 60), hit.index + 60);
        problems.push(`${what} on screen: …${around.replace(/\s+/g, " ")}…`);
      }
    }
    problems.push(...pageErrors.map((error) => `pageerror: ${error}`));

    if (problems.length) {
      test
        .info()
        .annotations.push(
          { type: "screen", description: shown.replace(/\s+/g, " ").slice(0, 300) },
          { type: "first console error", description: consoleErrors[0]?.slice(0, 300) ?? "none" },
        );
    }
  } finally {
    release();
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
  return problems;
}

test.describe("desktop", () => {
  for (const screen of DESKTOP) {
    for (const scenario of SCENARIOS) {
      test(`${screen.surface} ${screen.name} · ${scenario}`, async ({ page }) => {
        test.skip(scenario === "10,000 rows" && ON_A_GITHUB_RUNNER, TEN_THOUSAND_OFF_IN_CI);
        const known = KNOWN_FAILURES[test.info().title];
        test.fail(known !== undefined, known);
        expect(await judge(page, screen, scenario), test.info().title).toEqual([]);
      });
    }
  }
});

test.describe("phone at 390 px", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  for (const screen of PHONE) {
    for (const scenario of SCENARIOS) {
      test(`${screen.surface} ${screen.name} · ${scenario}`, async ({ page }) => {
        test.skip(scenario === "10,000 rows" && ON_A_GITHUB_RUNNER, TEN_THOUSAND_OFF_IN_CI);
        const known = KNOWN_FAILURES[test.info().title];
        test.fail(known !== undefined, known);
        expect(await judge(page, screen, scenario), test.info().title).toEqual([]);
      });
    }
  }
});
