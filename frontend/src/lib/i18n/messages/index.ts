/**
 * Message registry.
 *
 * Only the source/fallback dictionary (en) is imported statically; every other
 * language is loaded on demand (LOADERS) and cached in MESSAGES, so the full set of
 * 22 dictionaries (~2.3 MB) does not bloat the initial bundle. The translate script
 * (scripts/i18n-translate.mjs) regenerates the blocks between the AUTO-GENERATED markers.
 */

import { SOURCE_LOCALE, type Locale } from "../locales";
import type { Messages } from "../types";

// i18n:messages:imports (AUTO-GENERATED — do not edit by hand)
import en from "./en.json";
// /i18n:messages:imports

// Eagerly-available dictionaries. Only the source/fallback locale ships in the
// initial bundle; on-demand locales are cached in here by loadLocaleMessages().
export const MESSAGES: Partial<Record<Locale, Messages>> = { en };

const LOADERS: Partial<Record<Locale, () => Promise<{ default: Messages }>>> = {
  // i18n:messages:map (AUTO-GENERATED — do not edit by hand)
  nl: () => import("./nl.json"),
  de: () => import("./de.json"),
  fr: () => import("./fr.json"),
  es: () => import("./es.json"),
  pt: () => import("./pt.json"),
  it: () => import("./it.json"),
  fi: () => import("./fi.json"),
  sv: () => import("./sv.json"),
  nb: () => import("./nb.json"),
  da: () => import("./da.json"),
  pl: () => import("./pl.json"),
  cs: () => import("./cs.json"),
  sk: () => import("./sk.json"),
  sl: () => import("./sl.json"),
  et: () => import("./et.json"),
  lv: () => import("./lv.json"),
  lt: () => import("./lt.json"),
  el: () => import("./el.json"),
  hu: () => import("./hu.json"),
  ro: () => import("./ro.json"),
  bg: () => import("./bg.json"),
  // /i18n:messages:map
};

/** Languages a dictionary is available for (for the language switcher). */
export const AVAILABLE_LOCALES = [SOURCE_LOCALE, ...Object.keys(LOADERS)] as Locale[];

/** Load a language's dictionary on demand into MESSAGES (idempotent). */
export async function loadLocaleMessages(locale: Locale): Promise<void> {
  if (MESSAGES[locale]) return;
  const loader = LOADERS[locale];
  if (!loader) return;
  MESSAGES[locale] = (await loader()).default;
}
