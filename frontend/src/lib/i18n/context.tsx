"use client";

/**
 * i18n context.
 *
 * Provides the active language and a translation function t() to the entire
 * React tree.
 * - Resolution chain: active language → EN (source, always complete).
 * - Interpolation via {var}; simple plural selection via `count` + `_plural`.
 * - Persists the selection in localStorage + cookie, updates documentElement.lang.
 * - Keeps the runtime locale in sync so formatEur/formatDate use the correct
 *   Intl locale.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { ALL_LOCALES, SOURCE_LOCALE, isLocale, languageTag, type Locale } from "./locales";
import { AVAILABLE_LOCALES, loadLocaleMessages } from "./messages";
import { setActiveLocale } from "./runtime";
import { resolve, translate } from "./translate";
import type { TVars } from "./types";
import { writePreference } from "@/lib/reader-prefs";
import { subscribeAmountsCovered } from "@/lib/amount-mask";
import { subscribeInstallationRegion } from "@/lib/installation-region";

const STORAGE_KEY = "balance.locale";

interface I18nContextValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  availableLocales: Locale[];
  t: (key: string, vars?: TVars) => string;
  tList: (key: string) => string[];
}

const I18nContext = createContext<I18nContextValue | null>(null);

function detectInitialLocale(): Locale {
  if (typeof window === "undefined") return SOURCE_LOCALE;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored && isLocale(stored) && AVAILABLE_LOCALES.includes(stored)) return stored;
  } catch {
    // localStorage may be blocked
  }
  const nav = window.navigator.language?.slice(0, 2).toLowerCase();
  if (nav && isLocale(nav) && AVAILABLE_LOCALES.includes(nav)) return nav;
  return SOURCE_LOCALE;
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(SOURCE_LOCALE);
  /* COVERED AMOUNTS RIDE THE LANGUAGE ROUTE (#1090). The formatters read the covered flag by
     themselves; what they cannot do is make a screen redraw. A language switch already makes
     every reader of `t` redraw, so the flag's changes count here and `t` is minted anew on each —
     one route for "the figures on this screen must be written again". */
  const [coveredVersion, setCoveredVersion] = useState(0);
  useEffect(() => subscribeAmountsCovered(() => setCoveredVersion((v) => v + 1)), []);
  /* THE INSTALLATION'S COUNTRY AND ZONE RIDE THE SAME ROUTE (#1799): they decide how every date and
     number is written and which day is today, so when the backend's answer arrives (or changes in
     Settings) every reader of `t` draws again. */
  useEffect(() => subscribeInstallationRegion(() => setCoveredVersion((v) => v + 1)), []);

  // Keep runtime locale in sync before children render (formatters).
  setActiveLocale(locale);

  useEffect(() => {
    const detected = detectInitialLocale();
    if (detected === SOURCE_LOCALE) return;
    let cancelled = false;
    // Load the detected locale's dictionary before switching. Until it resolves
    // the UI stays on en via the fallback chain — the same en-first behaviour as
    // before locale dictionaries were code-split.
    void loadLocaleMessages(detected).finally(() => {
      if (!cancelled) setLocaleState(detected);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setActiveLocale(locale);
    if (typeof document !== "undefined") {
      document.documentElement.lang = languageTag(locale);
    }
  }, [locale]);

  const setLocale = useCallback((next: Locale) => {
    // Load the dictionary before switching so the UI doesn't briefly fall back
    // to en after the user picks a language.
    void loadLocaleMessages(next).finally(() => {
      setLocaleState(next);
      // The language is the reader's, not this browser's. `writePreference` keeps the mirror (the
      // first paint reads it synchronously) and hands the choice to the server as well.
      void writePreference("locale", next);
      try {
        document.cookie = `${STORAGE_KEY}=${next}; path=/; max-age=31536000; samesite=lax`;
      } catch {
        // ignore cookie errors
      }
    });
  }, []);

  const t = useCallback(
    (key: string, vars?: TVars): string => translate(locale, key, vars),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `coveredVersion` is the redraw, not an input
    [locale, coveredVersion],
  );

  const tList = useCallback(
    (key: string): string[] => {
      const value = resolve(locale, key);
      return Array.isArray(value) ? (value as string[]) : [];
    },
    [locale],
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      locale,
      setLocale,
      availableLocales: AVAILABLE_LOCALES.filter((l) => ALL_LOCALES.includes(l)),
      t,
      tList,
    }),
    [locale, setLocale, t, tList],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used within an I18nProvider");
  return ctx;
}

/** Short hook for just the translation function. */
export function useT(): I18nContextValue["t"] {
  return useI18n().t;
}
