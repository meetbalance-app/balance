import { beforeEach, describe, expect, it } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { I18nProvider, useI18n, useT } from "./context";
import { AVAILABLE_LOCALES, MESSAGES, loadLocaleMessages } from "./messages";
import { getActiveBcp47 } from "./runtime";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/locale": NO_ANSWER }));

function Probe() {
  const { locale, setLocale, t } = useI18n();
  return (
    <div>
      <span data-testid="locale">{locale}</span>
      <span data-testid="settings">{t("common.settings")}</span>
      <span data-testid="expiring">{t("header.statusTokenExpiring", { days: 3 })}</span>
      <span data-testid="single">{t("income.otherSources", { count: 1 })}</span>
      <span data-testid="plural">{t("income.otherSources", { count: 4 })}</span>
      <span data-testid="missing">{t("does.not.exist")}</span>
      <button type="button" onClick={() => setLocale("en")}>
        to-en
      </button>
      <button type="button" onClick={() => setLocale("de")}>
        to-de
      </button>
    </div>
  );
}

describe("i18n", () => {
  it("resolves EN source texts and interpolates variables", () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("settings")).toHaveTextContent("Settings");
    expect(screen.getByTestId("expiring")).toHaveTextContent("Token expires in 3d");
  });

  it("picks singular/plural based on count", () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("single")).toHaveTextContent("+ 1 other source");
    expect(screen.getByTestId("plural")).toHaveTextContent("+ 4 other sources");
  });

  it("groups a number in a sentence, and leaves a year alone", () => {
    /* The designer's question, pinned: is `count` the only placeholder that reaches a sentence
       without passing the formatter? It was not — `transactions.duplicatesShownOf` puts two
       four-figure quantities in one line under `shown` and `total`. So every number is grouped
       except the four where grouping is a defect, and both halves of that rule are worth a failing
       test if either drifts. */
    function Numbers() {
      const t = useT();
      return (
        <div>
          <span data-testid="quantity">
            {t("transactions.duplicatesShownOf", { shown: 1237, total: 1238 })}
          </span>
          <span data-testid="year">{t("categoryTrend.subtitleWindow", { year: 2026 })}</span>
        </div>
      );
    }
    render(
      <I18nProvider>
        <Numbers />
      </I18nProvider>,
    );
    // Which separator it is belongs to the locale; that there IS one belongs to the rule, so the
    // assertion accepts any of them and refuses the ungrouped form.
    const quantity = screen.getByTestId("quantity").textContent ?? "";
    expect(quantity).not.toContain("1237");
    expect(quantity).toMatch(/1[.,\u00a0\u202f]237/);
    expect(quantity).toMatch(/1[.,\u00a0\u202f]238/);
    const year = screen.getByTestId("year").textContent ?? "";
    expect(year).toContain("2026");
  });

  it("returns the key when no translation exists", () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("missing")).toHaveTextContent("does.not.exist");
  });

  it("switches language and re-translates the UI", async () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("settings")).toHaveTextContent("Settings");
    fireEvent.click(screen.getByText("to-en"));
    await waitFor(() => expect(screen.getByTestId("locale")).toHaveTextContent("en"));
    expect(screen.getByTestId("settings")).toHaveTextContent(MESSAGES.en?.common.settings ?? "");
    // de is loaded on demand; by the time the locale switches, MESSAGES.de exists.
    fireEvent.click(screen.getByText("to-de"));
    await waitFor(() => expect(screen.getByTestId("locale")).toHaveTextContent("de"));
    expect(screen.getByTestId("settings")).toHaveTextContent(MESSAGES.de!.common.settings);
  });

  it("tags the page American English, while the formatting tag stays the country's job", async () => {
    /* #1822: `en` is American English for every English reader, so the page says `en-US`. Dates
       and numbers are not decided by the language: they follow the installation's country
       (#1799), and until then the formatting tag stays what it was. */
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    fireEvent.click(screen.getByText("to-en"));
    await waitFor(() => expect(document.documentElement.lang).toBe("en-US"));
    expect(getActiveBcp47()).toBe("en-GB");
    fireEvent.click(screen.getByText("to-de"));
    await waitFor(() => expect(document.documentElement.lang).toBe("de-DE"));
  });

  it("useT returns the same translate function as useI18n", () => {
    function TProbe() {
      const t = useT();
      return <span data-testid="t">{t("common.save")}</span>;
    }
    render(
      <I18nProvider>
        <TProbe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("t")).toHaveTextContent("Save");
  });

  it("all loaded dictionaries have the same key structure as EN", async () => {
    // Dictionaries are code-split now, so pull them all in before comparing.
    await Promise.all(AVAILABLE_LOCALES.map((l) => loadLocaleMessages(l)));
    const keysOf = (obj: unknown, prefix = ""): string[] => {
      if (obj === null || typeof obj !== "object") return [prefix];
      if (Array.isArray(obj)) return [prefix];
      return Object.entries(obj as Record<string, unknown>).flatMap(([k, v]) =>
        keysOf(v, prefix ? `${prefix}.${k}` : k),
      );
    };
    const enKeys = new Set(keysOf(MESSAGES.en));
    for (const [locale, dict] of Object.entries(MESSAGES)) {
      if (locale === "en") continue;
      const localeKeys = keysOf(dict);
      for (const key of localeKeys) {
        expect(enKeys.has(key), `${locale}: unknown key ${key}`).toBe(true);
      }
      expect(localeKeys.length, `${locale}: key count`).toBe(enKeys.size);
    }
  });

  it("the broker kind's stem is never the stem of the local Investments feature", async () => {
    /* The designer's instruction to the translators, made mechanical (#416): the tile shows
       only the CASH side, so the kind's word may promise no holdings — in no language may its
       stem be the stem of the word the Investments feature carries in that language ("Is
       'broker' not established there, the local word for the intermediary is the right one —
       fr. courtier — never the local word for investing"). A retranslation that lands on
       "Beleggingen ×2" would read as the same surface twice, exactly where the distinction can
       go wrong. Stems compared crudely (first six letters of the feature word inside the kind
       label) because that is the failure shape: a shared root, not a shared suffix. */
    await Promise.all(AVAILABLE_LOCALES.map((l) => loadLocaleMessages(l)));
    for (const locale of AVAILABLE_LOCALES) {
      const dict = MESSAGES[locale];
      if (!dict) continue;
      const broker = (dict.accountsPanel.brokerAccount as string).toLowerCase();
      const invest = (dict.settings.investments.title as string).toLowerCase();
      const stem = invest.split(" ")[0]!.slice(0, 6);
      expect(
        broker.includes(stem),
        `${locale}: "${dict.accountsPanel.brokerAccount}" shares its stem with "${dict.settings.investments.title}"`,
      ).toBe(false);
    }
  });
});
