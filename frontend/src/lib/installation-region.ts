/**
 * THE INSTALLATION'S COUNTRY AND TIMEZONE, outside the React tree (#1799).
 *
 * The owner's decision of 30 September 2026: NOTATION FOLLOWS THE COUNTRY, NOT THE LANGUAGE. How a
 * date, a number and an amount are written, and which day a week starts on, come from the country
 * the installation is in; the language only chooses the words. And the DAY is the installation's:
 * "today" is the day in its timezone, the one the backend counts in (`today_local()`), not the
 * browser's. Both come from the backend (`GET /region`, `<InstallationRegionSync />`) and live
 * here, beside the language in `i18n/runtime.ts`, so a pure formatter can read them without a
 * parameter at each of its call sites.
 *
 * THE MIRROR. The first frame is painted before the request can answer, so the last answer is kept
 * in `localStorage` and read at load, the way the language and the theme are; the defaults are an
 * installation that never chose — the Netherlands on Amsterdam's clock, what the app assumed
 * before.
 *
 * AN INSTALLATION THAT NEVER CHOSE CHANGES NOTHING. Until a country is chosen (`chosen`: at the
 * first start, in Settings, or in `.env`), dates and numbers are written in the notation of the
 * reader's language, exactly as before the setting (`LOCALE_META`: English as en-GB, Dutch as
 * nl-NL). "An existing installation reads as the Netherlands and behaves exactly as today" holds
 * for an English reader too, whose Dutch installation would otherwise start writing CLDR's
 * English-in-the-Netherlands. Once chosen, the country writes the notation.
 *
 * THE RULE THAT JOINS A LANGUAGE TO A COUNTRY (`intlTagFor`). CLDR, which every browser's `Intl`
 * carries, writes a language in a country when it knows the pair: `en-US` "9/30/2026", `en-GB`
 * "30/09/2026", `en-NL` "1.842,50", `nl-NL` today's Dutch. For a pair it does not know — `nl-US`,
 * `de-US` — `Intl` falls back to the language's own notation, which is the language deciding after
 * all. So such a pair is written in the COUNTRY'S own locale (its likely language, CLDR's likely
 * subtags: `en-US` for the United States): its numbers and its dates, month names included. The
 * words the app itself writes stay in the reader's language (`getActiveLanguageTag`).
 *
 * AND THE BASE CURRENCY (#1851): the currency every figure that folds amounts together is computed
 * in, chosen from the country at the first start and fixed once the ledger has data. A formatter
 * given no currency writes an amount in it (`getBaseCurrency`), so a dollar installation prints
 * dollars without each call site naming them. The euro until the backend answers.
 */

/** The euro: the base of an installation the backend has not answered for yet, and the currency
 *  the notation's fingerprint is written in (`notationOf`). */
const EURO = "EUR";

/** Monday = 1 … Sunday = 7, `Intl.Locale`'s own numbering. */
export type IsoWeekday = 1 | 2 | 3 | 4 | 5 | 6 | 7;
type CldrDay = "mon" | "sun" | "sat" | "fri";

export interface InstallationRegionState {
  country: string;
  timeZone: string;
  /** CLDR's first day of the week for the country, served by the backend: the answer where the
   *  browser's `Intl.Locale` has no week data (Firefox). */
  firstWeekday: CldrDay;
  /** Whether the country was ever chosen; until it is, the language writes the notation. */
  chosen: boolean;
  /** ISO 4217: the installation's base currency (#1851). Absent in a mirror written before it
   *  existed, which reads as the euro. */
  baseCurrency?: string;
}

const MIRROR_KEY = "balance.region";

/** An installation that never chose. The backend's defaults (`INSTALLATION_COUNTRY`,
 *  `INSTALLATION_TIMEZONE`), mirrored for the first paint. */
export const DEFAULT_REGION: InstallationRegionState = {
  country: "NL",
  timeZone: "Europe/Amsterdam",
  firstWeekday: "mon",
  chosen: false,
  baseCurrency: EURO,
};

const CLDR_DAY_NUMBER: Record<CldrDay, IsoWeekday> = { mon: 1, fri: 5, sat: 6, sun: 7 };

function readMirror(): InstallationRegionState {
  try {
    const raw = typeof window === "undefined" ? null : window.localStorage.getItem(MIRROR_KEY);
    if (!raw) return DEFAULT_REGION;
    const parsed = JSON.parse(raw) as Partial<InstallationRegionState>;
    return isValid(parsed) ? (parsed as InstallationRegionState) : DEFAULT_REGION;
  } catch {
    return DEFAULT_REGION;
  }
}

function isValid(value: Partial<InstallationRegionState>): boolean {
  if (typeof value.country !== "string" || !/^[A-Z]{2}$/.test(value.country)) return false;
  if (typeof value.timeZone !== "string") return false;
  if (!value.firstWeekday || !(value.firstWeekday in CLDR_DAY_NUMBER)) return false;
  if (typeof value.chosen !== "boolean") return false;
  if (value.baseCurrency !== undefined && !/^[A-Z]{3}$/.test(value.baseCurrency)) return false;
  return knowsZone(value.timeZone);
}

function knowsZone(timeZone: string): boolean {
  try {
    new Intl.DateTimeFormat("en", { timeZone });
    return true;
  } catch {
    return false;
  }
}

let state: InstallationRegionState = readMirror();
const listeners = new Set<() => void>();
const tagCache = new Map<string, string>();

export function getInstallationRegion(): InstallationRegionState {
  return state;
}

export function getInstallationCountry(): string {
  return state.country;
}

export function getInstallationTimeZone(): string {
  return state.timeZone;
}

/** The installation's base currency (#1851): what a formatter writes an amount in when it is
 *  given no currency, and what the server's totals are in. */
export function getBaseCurrency(): string {
  return state.baseCurrency ?? EURO;
}

/** Take the backend's answer. A zone the browser does not know is refused alone and the current one
 *  kept, the country and the base taken all the same (#2004); a change is mirrored and every
 *  subscriber told, so the screens redraw. */
export function setInstallationRegion(answer: InstallationRegionState): void {
  const next =
    typeof answer.timeZone === "string" && knowsZone(answer.timeZone)
      ? answer
      : { ...answer, timeZone: state.timeZone };
  if (!isValid(next)) return;
  if (
    next.country === state.country &&
    next.timeZone === state.timeZone &&
    next.firstWeekday === state.firstWeekday &&
    next.chosen === state.chosen &&
    (next.baseCurrency ?? EURO) === getBaseCurrency()
  ) {
    return;
  }
  state = {
    country: next.country,
    timeZone: next.timeZone,
    firstWeekday: next.firstWeekday,
    chosen: next.chosen,
    baseCurrency: next.baseCurrency ?? EURO,
  };
  try {
    window.localStorage.setItem(MIRROR_KEY, JSON.stringify(state));
  } catch {
    // Storage blocked: this load still has it; the next one paints the default first.
  }
  listeners.forEach((listener) => listener());
}

export function subscribeInstallationRegion(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Everything that decides how a tag writes a number and a date — the fingerprint `intlTagFor`
 *  compares a pair against its bare language with. */
function notationOf(tag: string): string {
  const day = new Date(Date.UTC(2026, 8, 30, 15, 4));
  return [
    new Intl.NumberFormat(tag, { minimumFractionDigits: 2 }).format(1234567.5),
    new Intl.NumberFormat(tag, { style: "currency", currency: EURO }).format(1234.5),
    new Intl.DateTimeFormat(tag, { timeZone: "UTC" }).format(day),
    new Intl.DateTimeFormat(tag, { timeZone: "UTC", dateStyle: "medium" }).format(day),
    new Intl.DateTimeFormat(tag, { timeZone: "UTC", timeStyle: "short" }).format(day),
  ].join("|");
}

/**
 * The `Intl` tag that writes numbers and dates for a reader of `language` in `country`: the pair
 * where CLDR knows it (the language's own country, or a pair whose notation differs from the bare
 * language's), else the country's own locale. See the module comment.
 */
export function intlTagFor(language: string, country: string): string {
  const key = `${language}-${country}`;
  const cached = tagCache.get(key);
  if (cached) return cached;
  let tag = key;
  try {
    const home = new Intl.Locale(language).maximize().region;
    if (home !== country && notationOf(key) === notationOf(language)) {
      const own = new Intl.Locale(`und-${country}`).maximize();
      tag = `${own.language}-${country}`;
    }
  } catch {
    tag = language;
  }
  tagCache.set(key, tag);
  return tag;
}

/** The first day of the week for `tag`'s region: `Intl.Locale`'s week data where the runtime has
 *  it (`getWeekInfo()`, or the older `weekInfo` getter), else the day the backend served from CLDR. */
export function firstDayOfWeek(tag: string): IsoWeekday {
  try {
    const locale = new Intl.Locale(tag) as Intl.Locale & {
      getWeekInfo?: () => { firstDay: number };
      weekInfo?: { firstDay: number };
    };
    const info = locale.getWeekInfo?.() ?? locale.weekInfo;
    if (info && info.firstDay >= 1 && info.firstDay <= 7) return info.firstDay as IsoWeekday;
  } catch {
    // No week data in this runtime: the served table below.
  }
  return CLDR_DAY_NUMBER[state.firstWeekday] ?? 1;
}

/** The installation's calendar day of an instant, "YYYY-MM-DD". */
export function isoDayIn(moment: Date, timeZone: string = state.timeZone): string {
  const part = Object.fromEntries(
    new Intl.DateTimeFormat("en", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    })
      .formatToParts(moment)
      .map(({ type, value }) => [type, value]),
  );
  return `${part.year}-${part.month}-${part.day}`;
}
