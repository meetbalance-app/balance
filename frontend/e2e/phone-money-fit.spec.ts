import { expect, test, type Locator, type Page } from "@playwright/test";

import en from "../src/lib/i18n/messages/en.json";
import nl from "../src/lib/i18n/messages/nl.json";

import { answerMoneyReads, type Scale } from "./helpers/phone-figures";
import { DEFECTS, measureFit, settle } from "./helpers/phone-fit";

/**
 * THE PHONE'S MONEY SCREENS AT 360 AND 390 PX, IN BOTH THEMES (#2655): nothing scrolls sideways, no
 * figure is cut, broken or lies over another, a thumb can hit every control, and the text can be
 * read. `helpers/phone-fit.ts` says how each is measured.
 *
 * TWO READINGS, BECAUSE THE TWO HALVES DEPEND ON DIFFERENT THINGS. What fits depends on the width,
 * the words and the figures, and not on the theme; what can be read depends on the theme, and not
 * on the size of a figure. So light carries the widest case, Dutch words and `extreme` figures, and
 * dark the everyday one, and four tests per view cover every pair that can differ.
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

async function expectFit(page: Page, scope: Locator[], what: string) {
  for (const s of scope) await expect(s, what).toBeVisible();
  const report = await measureFit(page, scope);
  expect(report.sideways, `${what}: the page scrolls sideways`).toBe(0);
  for (const defect of DEFECTS) expect(report[defect], `${what}: ${defect}`).toEqual([]);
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
  }
}
