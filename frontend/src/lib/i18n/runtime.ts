/**
 * Runtime locale.
 *
 * Tracks the active language outside the React tree so pure formatter helpers
 * (formatEur, formatDate, …) use the correct Intl locale without every call
 * site needing to pass it through. The I18nProvider keeps this in sync with
 * React state.
 */

import { LOCALE_META, SOURCE_LOCALE, type Locale } from "./locales";
import { MESSAGES } from "./messages";
import {
  firstDayOfWeek,
  getInstallationCountry,
  getInstallationRegion,
  intlTagFor,
} from "@/lib/installation-region";

let activeLocale: Locale = SOURCE_LOCALE;

export function setActiveLocale(locale: Locale): void {
  activeLocale = locale;
}

/**
 * The tag every NUMBER and DATE formatter writes with: the active language in the installation's
 * country (#1799, the owner's decision of 30 September 2026 — notation follows the country, the
 * language chooses the words). `nl` in the Netherlands is `nl-NL`, as it always was; `en` in the
 * United States `en-US`, in the United Kingdom `en-GB`. The rule for a pair CLDR does not know is
 * `intlTagFor`'s. An installation that never chose its country writes as before the setting:
 * the language's own tag (`installation-region.ts`).
 */
export function getActiveBcp47(): string {
  if (!getInstallationRegion().chosen) return LOCALE_META[activeLocale].bcp47;
  return intlTagFor(activeLocale, getInstallationCountry());
}

/**
 * The tag for WORDS the platform writes — a country's name, "2 days ago", the order of names in a
 * list, the language a report or a digest is asked for in: always the reader's language, with the
 * installation's country as its region. Where `getActiveBcp47` falls back to the country's own
 * locale for a pair CLDR does not know, this keeps the language.
 */
export function getActiveLanguageTag(): string {
  if (!getInstallationRegion().chosen) return LOCALE_META[activeLocale].bcp47;
  return `${activeLocale}-${getInstallationCountry()}`;
}

/** The first column of a calendar: the installation's country's first day of the week (#1799),
 *  numbered the way `Date.getDay()` numbers days — 0 is Sunday, 1 Monday. */
export function getWeekStartDay(): number {
  return firstDayOfWeek(getActiveBcp47()) % 7;
}

/**
 * One message, outside the React tree — for a formatter that has to say a WORD.
 *
 * `formatRelativeTime` says everything through `Intl.RelativeTimeFormat`, which knows "2 hours
 * ago" and "yesterday" in every locale the app ships. It does not know "just now": the platform's
 * word for zero is "now", and her F7 rung under an hour is `zojuist`. That one word is a message
 * like any other, read here by the same fallback the provider uses (the active locale, then the
 * source), so a formatter stays a formatter and the dictionary stays the dictionary.
 */
export function messageOf(key: string): string | undefined {
  for (const locale of [activeLocale, SOURCE_LOCALE]) {
    const value = key
      .split(".")
      .reduce<unknown>(
        (node, part) =>
          node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined,
        MESSAGES[locale],
      );
    if (typeof value === "string") return value;
  }
  return undefined;
}
