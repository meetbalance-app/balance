import { expect, test, type Locator, type Page } from "@playwright/test";

import en from "../src/lib/i18n/messages/en.json";
import nl from "../src/lib/i18n/messages/nl.json";

import { answerMoneyReads, type Scale } from "./helpers/phone-figures";
import { DEFECTS, measureFit, settle } from "./helpers/phone-fit";
import type { QuestionRead, QuestionsOverview, TransactionRead } from "../src/lib/types";

/**
 * THE PHONE'S SCREENS AT 360 AND 390 PX, IN BOTH THEMES (#2655): nothing scrolls sideways, no
 * figure is cut, broken or lies over another, a thumb can hit every control, and the text can be
 * read. `helpers/phone-fit.ts` says how each is measured.
 *
 * TWO READINGS, BECAUSE THE TWO HALVES DEPEND ON DIFFERENT THINGS. What fits depends on the width,
 * the words and the figures, and not on the theme; what can be read depends on the theme, and not
 * on the size of a figure. So light carries the widest case, Dutch words and `extreme` figures, and
 * dark the everyday one, and four tests per view cover every pair that can differ.
 *
 * AND THE NARROWEST PHONE STILL SOLD, 320 PX, at everyday figures: a card's title of one long word
 * lay under the figure beside it there. Its text size is not judged: a chart's labels shrink with
 * the drawing, to 9.4 px at that width.
 *
 * THE FIGURES ARE THE BROWSER'S, NOT THE STACK'S (`helpers/phone-figures.ts`). This measures the
 * drawing: nothing here reads a sum, and nothing is written to the suite's database. The service
 * worker is off because a request it makes passes no `page.route`.
 */
test.use({ serviceWorkers: "block" });

type Lang = "en" | "nl";

const READINGS: { theme: "light" | "dark"; lang: Lang; scale: Scale }[] = [
  { theme: "light", lang: "nl", scale: "extreme" },
  { theme: "dark", lang: "en", scale: "typical" },
];

const WORDS = {
  en: {
    safeToSpend: en.safeToSpend.title,
    budgets: en.budget.title,
    forecast: en.mobile.forecastTitle,
    upcoming: en.mobile.upcomingTitle,
  },
  nl: {
    safeToSpend: nl.safeToSpend.title,
    budgets: nl.budget.title,
    forecast: nl.mobile.forecastTitle,
    upcoming: nl.mobile.upcomingTitle,
  },
};

/** The card of the phone's dashboard that carries this title. */
function card(page: Page, title: string): Locator {
  return page.locator("main .shadow-soft").filter({ has: page.getByText(title, { exact: true }) });
}

async function open(
  page: Page,
  path: string,
  width: number,
  theme: string,
  lang: Lang,
  scale: Scale,
) {
  await page.setViewportSize({ width, height: 800 });
  await page.addInitScript(
    ([t, l]) => {
      window.localStorage.setItem("balance-theme", t!);
      window.localStorage.setItem("balance.locale", l!);
      // Its invitation is a card of the sign-in side, which this issue may not change.
      window.localStorage.setItem("balance.app-lock-onboarding.v1", "1");
    },
    [theme, lang],
  );
  await answerMoneyReads(page, scale);
  await page.goto(path);
  await expect(page.getByRole("button", { name: /scroll to top|naar boven/i })).toBeVisible({
    timeout: 15_000,
  });
  await settle(page);
}

/** Two payments and their totals: a long name in, a five-figure amount out. */
async function answerPayments(page: Page) {
  const row = (
    id: string,
    counterparty_name: string,
    amount: number,
  ): Partial<TransactionRead> => ({
    id,
    account_id: "a1",
    booking_date: "2026-11-09",
    amount,
    currency: "EUR",
    counterparty_name,
    category_id: "cat_shopping",
    is_internal_transfer: false,
    tags: [],
    splits: [],
  });
  const items = [
    row("t1", "Lindeboom", -12345.67),
    row("t2", "Stichting Beheer Derdengelden Betaaldiensten", 987.65),
  ];
  await page.route(/\/api\/v1\/transactions(\?|$)/, (route) =>
    route.fulfill({ json: { items, total: 1631, page: 1, page_size: 50, pages: 33 } }),
  );
  await page.route(/\/api\/v1\/transactions\/summary(\?|$)/, (route) =>
    route.fulfill({
      json: {
        base_currency: "EUR",
        count: 1631,
        counterparties: 2,
        total_abs_base: 13333.32,
        net_base: -11358.02,
      },
    }),
  );
}

/** One question with its payments and a second waiting, whatever the suite's own ledger holds. */
async function answerQuestions(page: Page) {
  const question = (id: string, party: string): QuestionRead => ({
    id,
    kind: "category",
    party,
    rows: 16,
    row_ids: [id],
    amount_total: 233,
    amount_min: 7,
    amount_max: 28,
    currency: "EUR",
    certain: true,
    candidates: ["cat_groceries", "cat_shopping", "cat_dining"],
    reason: { source: "engine" },
    pattern: null,
    trip: null,
    direction: "out",
    recent: [15.5, 13.52, 11.74].map((amount, i) => ({
      id: `${id}-${i}`,
      booking_date: `2026-1${i}-09`,
      description: "Card payment",
      amount: -amount,
      currency: "EUR",
    })),
  });
  const questions = [
    question("q1", "Lindeboom"),
    question("q2", "Stichting Beheer Derdengelden Betaaldiensten"),
  ];
  const overview: QuestionsOverview = {
    share: 0.92,
    total_rows: 1631,
    round: {
      size: 2,
      answered: 0,
      start_share: 0.92,
      goal_share: 0.94,
      finished: false,
      ids: questions.map((q) => q.id),
    },
    questions,
    remaining_with_impact: 2,
    remaining_single: 0,
  };
  await page.route(/\/api\/v1\/questions(\?|$)/, (route) => route.fulfill({ json: overview }));
}

async function expectFit(
  page: Page,
  scope: Locator[],
  what: string,
  judged: readonly (typeof DEFECTS)[number][] = DEFECTS,
) {
  for (const s of scope) await expect(s, what).toBeVisible();
  const report = await measureFit(page, scope);
  expect(report.sideways, `${what}: the page scrolls sideways`).toBe(0);
  for (const defect of judged) expect(report[defect], `${what}: ${defect}`).toEqual([]);
}

for (const width of [360, 390]) {
  for (const { theme, lang, scale } of READINGS) {
    const name = `${width} px, ${theme}, ${lang}, ${scale}`;

    test(`Safe to spend, ${name}`, async ({ page }) => {
      test.setTimeout(45_000);
      await open(page, "/", width, theme, lang, scale);
      await expectFit(page, [card(page, WORDS[lang].safeToSpend)], "Safe to spend");
    });

    test(`the forecast and its next payments, ${name}`, async ({ page }) => {
      test.setTimeout(45_000);
      await open(page, "/", width, theme, lang, scale);
      await expectFit(
        page,
        [card(page, WORDS[lang].forecast), card(page, WORDS[lang].upcoming)],
        "the forecast",
      );
    });

    test(`the budget overview, ${name}`, async ({ page }) => {
      test.setTimeout(60_000);
      await open(page, "/", width, theme, lang, scale);
      await expectFit(page, [card(page, WORDS[lang].budgets)], "the dashboard's budgets");
      await open(page, "/budgets", width, theme, lang, scale);
      await expectFit(page, [], "/budgets");
    });

    test(`insights, every tab, ${name}`, async ({ page }) => {
      test.setTimeout(90_000);
      await open(page, "/insights", width, theme, lang, scale);
      const tabs = page.locator("main button[aria-label]:has(svg)").filter({ hasNotText: /./ });
      await expect(tabs).toHaveCount(4);
      for (const i of [0, 1, 2, 3]) {
        await tabs.nth(i).click();
        await settle(page);
        await expectFit(page, [], `/insights, tab ${i + 1}`);
      }
    });

    test(`the whole dashboard, ${name}`, async ({ page }) => {
      test.setTimeout(60_000);
      await open(page, "/", width, theme, lang, scale);
      await expectFit(page, [], "/");
    });

    test(`the settings, ${name}`, async ({ page }) => {
      test.setTimeout(45_000);
      await open(page, "/settings", width, theme, lang, scale);
      await expect(page.locator('[data-settings-row="region"]')).toBeVisible();
      await expectFit(page, [], "/settings");
    });

    test(`the payments and the questions, ${name}`, async ({ page }) => {
      test.setTimeout(60_000);
      await answerPayments(page);
      await open(page, "/transactions", width, theme, lang, scale);
      await expect(page.getByText("Lindeboom", { exact: true })).toBeVisible();
      await expectFit(page, [], "/transactions");
      await answerQuestions(page);
      await open(page, "/questions", width, theme, lang, scale);
      await expect(page.getByText("Lindeboom", { exact: true })).toBeVisible();
      await expectFit(page, [], "/questions");
    });
  }
}

for (const path of ["/", "/budgets", "/insights", "/transactions", "/questions", "/settings"]) {
  test(`${path} on the narrowest phone, 320 px`, async ({ page }) => {
    test.setTimeout(60_000);
    if (path === "/questions") await answerQuestions(page);
    if (path === "/transactions") await answerPayments(page);
    await open(page, path, 320, "light", "nl", "typical");
    if (path === "/questions" || path === "/transactions")
      await expect(page.getByText("Lindeboom", { exact: true })).toBeVisible();
    const judged = DEFECTS.filter((defect) => defect !== "tinyText");
    await expectFit(page, [], path, judged);
  });
}
