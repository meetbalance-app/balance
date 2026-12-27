/**
 * Locale registry.
 *
 * Contains all languages supported by Enable Banking (EEA + UK).
 * EN is the source language. Languages with a message file in ./messages are
 * "available" and appear in the language picker; others are filled in by the
 * translation script (scripts/i18n-translate.mjs) and then marked available.
 */

export type Locale =
  | "nl"
  | "en"
  | "de"
  | "fr"
  | "es"
  | "pt"
  | "it"
  | "fi"
  | "sv"
  | "nb"
  | "da"
  | "pl"
  | "cs"
  | "sk"
  | "sl"
  | "et"
  | "lv"
  | "lt"
  | "el"
  | "hu"
  | "ro"
  | "bg";

export interface LocaleMeta {
  /** Display name of the language. */
  label: string;
  /** BCP47 tag for Intl formatting. */
  bcp47: string;
  /**
   * The tag of the language the words are written in, where it is not the formatting tag.
   * `en` is American English for every English reader (#1822), while dates and numbers are not
   * the language's to decide: they follow the installation's country (#1799).
   */
  lang?: string;
}

/** All Enable Banking covered locales with display name and Intl tag. */
export const LOCALE_META: Record<Locale, LocaleMeta> = {
  nl: { label: "Nederlands", bcp47: "nl-NL" },
  en: { label: "English", bcp47: "en-GB", lang: "en-US" },
  de: { label: "Deutsch", bcp47: "de-DE" },
  fr: { label: "Français", bcp47: "fr-FR" },
  es: { label: "Español", bcp47: "es-ES" },
  pt: { label: "Português", bcp47: "pt-PT" },
  it: { label: "Italiano", bcp47: "it-IT" },
  fi: { label: "Suomi", bcp47: "fi-FI" },
  sv: { label: "Svenska", bcp47: "sv-SE" },
  nb: { label: "Norsk", bcp47: "nb-NO" },
  da: { label: "Dansk", bcp47: "da-DK" },
  pl: { label: "Polski", bcp47: "pl-PL" },
  cs: { label: "Čeština", bcp47: "cs-CZ" },
  sk: { label: "Slovenčina", bcp47: "sk-SK" },
  sl: { label: "Slovenščina", bcp47: "sl-SI" },
  et: { label: "Eesti", bcp47: "et-EE" },
  lv: { label: "Latviešu", bcp47: "lv-LV" },
  lt: { label: "Lietuvių", bcp47: "lt-LT" },
  el: { label: "Ελληνικά", bcp47: "el-GR" },
  hu: { label: "Magyar", bcp47: "hu-HU" },
  ro: { label: "Română", bcp47: "ro-RO" },
  bg: { label: "Български", bcp47: "bg-BG" },
};

/** Source language: always complete, serves as the ultimate fallback. */
export const SOURCE_LOCALE: Locale = "en";

/** Intermediate fallback before the source. */
export const FALLBACK_LOCALE: Locale = "en";

/** All known locale codes. */
export const ALL_LOCALES = Object.keys(LOCALE_META) as Locale[];

/** The tag `<html lang>` carries: the language the page is written in. */
export function languageTag(locale: Locale): string {
  return LOCALE_META[locale].lang ?? LOCALE_META[locale].bcp47;
}

export function isLocale(value: string): value is Locale {
  return value in LOCALE_META;
}
