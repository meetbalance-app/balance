/**
 * Utility helpers
 */

import { coverIfAmountsCovered } from "./amount-mask";
import { getActiveBcp47, getActiveLanguageTag, messageOf } from "./i18n/runtime";
import { getBaseCurrency, getInstallationTimeZone } from "./installation-region";
import { type MinorAmount, minorExponent, parseMinor } from "./money";
import { installationToday, instantIsoDate } from "./dates";

/**
 * Force the negative sign to U+2212 MINUS.
 *
 * `check-amount-sign.mjs` requires U+2212: only that glyph is drawn to the digit width, so a mixed
 * set breaks the tabular alignment that carries the sign for a red/green-blind reader. `Intl`
 * emits U+002D in some languages and U+2212 in others, so every amount is normalised here.
 *
 * Presentation only: no rounding, no comparison, nothing ADR-0003's Float semantics rest on.
 * A formatted currency string carries no other hyphen, so a blanket replace is safe.
 */
export function withMinusSign(formatted: string): string {
  return formatted.replace(/-/g, "−");
}

/**
 * What KIND of number this is — R12, and the caller is the only one who knows.
 *
 * - `exact` — a measurement: a balance, safe-to-spend, one transaction, a committed amount.
 *   Carries cents — its currency's minor units: fils for the dinar, none for the yen — and never
 *   abbreviates.
 * - `sum` — a rollup: a portfolio, a month total, an average, a forecast, a budget, net worth.
 *   Cents on a rollup are false precision, so it has none. Never abbreviates.
 * - `row` — a figure in a list or a label, where the column matters more than the last three
 *   digits. Abbreviates from € 10.000 with one decimal, dropped when it is zero ("€ 385K", never
 *   "€ 385,0K" — her A12), and not a cent below it.
 *
 * There is deliberately no `answer` kind. "An answer is never abbreviated" needs no rule of its
 * own: an answer is either a measurement or a rollup, and neither abbreviates. Her own card set
 * proves the answer position does not decide cents — *Veilig om uit te geven* answers € 3.401,07
 * and *Begrotingen* answers € 1.835, on the same row of the same page.
 */
export type AmountKind = "exact" | "sum" | "row";

/** Abbreviation floor (R12): below this a row figure is spelled out in full. */
const ABBREVIATE_FROM = 10_000;

/** An abbreviated figure's unit, decided on the thousands AS PRINTED with `decimals` (#2150):
 *  999,960 is 999.96 thousand, which prints as 1,000, so it is 1M. */
function abbreviation(value: number, decimals: number): { scaled: number; unit: "K" | "M" } {
  const thousands = new Intl.NumberFormat("en", {
    maximumFractionDigits: decimals,
    useGrouping: false,
  }).format(Math.abs(value) / 1_000);
  const millions = Math.abs(value) >= 1_000_000 || Number(thousands) >= 1_000;
  return { scaled: value / (millions ? 1_000_000 : 1_000), unit: millions ? "M" : "K" };
}

/**
 * NOT MEASURED — her F1 rule 39: "`null` wordt een kastlijntje, `0` blijft `€ 0`".
 *
 * "Nul is een meting." A balance of zero is a fact; a figure never computed is an absence, and the
 * two may not look the same. A caller that genuinely means zero passes `0`.
 */
export const NOT_MEASURED = "\u2014";

/**
 * A formatted amount, split so the CURRENCY SYMBOL can be a control on its own.
 *
 * Split out of the finished string rather than re-formatted, so `formatEur`'s decisions hold and the
 * three pieces re-join to exactly the string it returned. The symbol's side comes from the locale,
 * so this searches for the glyph; when none is found `symbol` is empty and the caller renders text.
 */
/**
 * The currency glyph and WHICH SIDE it goes, without formatting an amount to find out.
 *
 * Dutch writes "€ 12,50" and German "12,50 €". Answered from the locale alone: the caller has an
 * empty box, not an amount. An empty `symbol` means Intl produced no currency part.
 */
export function currencyAffix(currency: string = getBaseCurrency()): {
  symbol: string;
  leads: boolean;
} {
  const parts = new Intl.NumberFormat(getActiveBcp47(), {
    style: "currency",
    currency,
    currencyDisplay: "narrowSymbol",
  }).formatToParts(0);
  const index = parts.findIndex((part) => part.type === "currency");
  return { symbol: index === -1 ? "" : (parts[index]?.value ?? ""), leads: index === 0 };
}

export function splitCurrencySymbol(
  formatted: string,
  currency: string = getBaseCurrency(),
): { before: string; symbol: string; after: string } {
  const { symbol } = currencyAffix(currency);
  const at = symbol ? formatted.indexOf(symbol) : -1;
  if (at === -1) return { before: formatted, symbol: "", after: "" };
  return {
    before: formatted.slice(0, at),
    symbol,
    after: formatted.slice(at + symbol.length),
  };
}

export function formatEur(
  amount: number | null | undefined,
  kind: AmountKind = "exact",
  /** The installation's base when none is given (#1851): an amount without a currency is a
   *  figure the server computed in the base, read from `/region` (`getBaseCurrency`). */
  currency: string = getBaseCurrency(),
  /**
   * A leading "+" — R12: "plus alleen bij een verandering, nooit bij een stand."
   *
   * Only the caller knows whether the value is a change, so it is a parameter; a plus needs a rise,
   * so zero never carries one.
   */
  showPlus = false,
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return NOT_MEASURED;
  const raw = amount;
  // Normalise NEGATIVE ZERO: Intl renders -0 as "-0" (a negated zero total read "€ -0").
  // Presentation only: no rounding, no comparison.
  const value = raw === 0 ? 0 : raw;
  const code =
    currency && /^[A-Za-z]{3}$/.test(currency) ? currency.toUpperCase() : getBaseCurrency();
  const locale = getActiveBcp47();

  // Abbreviation is spelled out here: Intl's `compact` notation has no floor and no fixed
  // vocabulary (it abbreviates from 1.000 and spells millions per locale, "€ 1,2 mln.").
  if (kind === "row" && Math.abs(value) >= ABBREVIATE_FROM) {
    const { scaled, unit } = abbreviation(value, 1);
    const num = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(scaled);
    /* The symbol's SIDE comes from the locale (`formatToParts`), so an abbreviated row and the
       full row above it put it on the same end. */
    const parts = new Intl.NumberFormat(locale, {
      style: "currency",
      currency: code,
      currencyDisplay: "narrowSymbol",
    }).formatToParts(0);
    const symbolIndex = parts.findIndex((p) => p.type === "currency");
    const symbol = parts[symbolIndex]?.value ?? code;
    const symbolLeads = symbolIndex === 0;
    const digits = `${num.replace("-", "").replace("−", "")}${unit}`;
    // U+00A0 between symbol and digits, as Intl itself writes it: her F1, and a row figure that
    // could otherwise break between "€" and "1,2K" at a column's edge (L45-22).
    const abbreviated = signed(
      value,
      symbolLeads ? `${symbol}\u00a0${digits}` : `${digits}\u00a0${symbol}`,
    );
    return coverIfAmountsCovered(
      showPlus && value > 0 && !printsAsZero(abbreviated) ? `+${abbreviated}` : abbreviated,
    );
  }

  /* EXACT IS THE CURRENCY'S OWN GRID (#1906): a cap of two cut a dinar amount's last fil
     ("KWD 1.23" for 1.234) and let a yen amount carry a fraction it does not have. */
  const body = signed(
    value,
    new Intl.NumberFormat(locale, {
      style: "currency",
      currency: code,
      maximumFractionDigits: kind === "exact" ? minorExponent(code) : 0,
    }).format(Math.abs(value)),
  );
  /* COVERED WHILE THE MOMENT LASTS (#1090): the symbol stays, the digits become four blocks —
     here, at the end of every money formatter, so every figure that goes through one is covered
     at once and nothing is asked of the 475 call sites. */
  return coverIfAmountsCovered(showPlus && value > 0 && !printsAsZero(body) ? `+${body}` : body);
}

/**
 * Whether a formatted absolute amount shows no digit but zeros — "€ 0,00", "0 €", "€ 0,0K".
 *
 * THE SIGN IS DECIDED ON WHAT PRINTS: `−0.004` rounds to zero, and a minus in front of "€ 0,00"
 * reads as a debt (her F1, row 7). Presentation only.
 */
function printsAsZero(formattedAbs: string): boolean {
  return !/[1-9]/.test(formattedAbs);
}

/**
 * Put the minus in FRONT of the whole amount, symbol included: "−€ 1.902", not "€ −1.902".
 *
 * `Intl` puts the sign after the symbol for nl-NL and before it elsewhere; formatting the ABSOLUTE
 * value and prefixing the glyph gives one shape in every locale. `withMinusSign` still runs over the
 * result, so every amount passes the one place the U+2212 rule is enforced.
 */
function signed(value: number, formattedAbs: string): string {
  return withMinusSign(
    value < 0 && !printsAsZero(formattedAbs) ? `−${formattedAbs}` : formattedAbs,
  );
}

/**
 * Format an amount in WHOLE units of its currency — € 18.240, $ 16.400 — with the currency's
 * short symbol rather than its regional one.
 *
 * For converted amounts: cents on a figure out of an exchange rate are false precision. The narrow
 * symbol because a Dutch reader wants "$", not Intl's "US$". Presentation only. BOTH money gates
 * know this name (`check-amount-sign.mjs`, `check-amount-tabular.mjs`): a formatter they do not know
 * is one whose amounts leave the gate silently.
 */
export function formatWholeCurrency(
  amount: number | null | undefined,
  currency: string = getBaseCurrency(),
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return NOT_MEASURED;
  const raw = amount;
  const value = raw === 0 ? 0 : raw;
  const code =
    currency && /^[A-Za-z]{3}$/.test(currency) ? currency.toUpperCase() : getBaseCurrency();
  return coverIfAmountsCovered(
    signed(
      value,
      new Intl.NumberFormat(getActiveBcp47(), {
        style: "currency",
        currency: code,
        currencyDisplay: "narrowSymbol",
        maximumFractionDigits: 0,
      }).format(Math.abs(value)),
    ),
  );
}

/**
 * Format monetary values with a fixed number of decimals: the currency's own (#1906), two for the
 * euro, none for the yen, three for the dinar.
 */
export function formatMoney(
  amount: number | null | undefined,
  currency: string = getBaseCurrency(),
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return NOT_MEASURED;
  const value = amount;
  const code =
    currency && /^[A-Za-z]{3}$/.test(currency) ? currency.toUpperCase() : getBaseCurrency();
  const decimals = minorExponent(code);
  return coverIfAmountsCovered(
    signed(
      value,
      new Intl.NumberFormat(getActiveBcp47(), {
        style: "currency",
        currency: code,
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }).format(Math.abs(value)),
    ),
  );
}

/**
 * The minor units the formatters PRINT for `amount` in `currency` (#1906), or null past what a
 * number holds exactly: what a sum of printed parts adds, such as the report's rounding line.
 *
 * NOT `toFixed`, which rounds the binary value (1.045 is 1.04499… and became 1.04 under a row printed
 * €1.05). The digits come back as plain text for `parseMinor`, so the language changes nothing.
 */
export function printedMinor(amount: number, currency: string): MinorAmount | null {
  const exponent = minorExponent(currency);
  const text = new Intl.NumberFormat(getActiveBcp47(), {
    numberingSystem: "latn",
    useGrouping: false,
    minimumFractionDigits: exponent,
    maximumFractionDigits: exponent,
  })
    .formatToParts(amount)
    .map((part) =>
      part.type === "minusSign"
        ? "-"
        : part.type === "decimal"
          ? "."
          : part.type === "integer" || part.type === "fraction"
            ? part.value
            : "",
    )
    .join("");
  return parseMinor(text, currency);
}

/**
 * A decimal number in the reader's own language — "5,9", not "5.9".
 *
 * `toFixed` always emits a POINT, an English separator beside amounts Intl spelled in Dutch. Money
 * never comes through here; this is for a percentage, a runway in months, a ratio.
 */
export function formatDecimal(value: number, digits = 1): string {
  if (!Number.isFinite(value)) return NOT_MEASURED;
  /* Through `withMinusSign` like money: `Intl` yields U+002D in some languages and U+2212 in others,
     and a percentage is compared in a column too. */
  /* Covered with the money (#1090): a runway in months or a ratio says as much about the
     finances as the amount it was made from. */
  return coverIfAmountsCovered(
    withMinusSign(
      new Intl.NumberFormat(getActiveBcp47(), {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }).format(value),
    ),
  );
}

/**
 * A percentage, under R12: **one decimal below 10%, none above it.**
 *
 * The rule is about what the decimal is worth. At 4,3% the tenth is a tenth of the figure and
 * carries information; at 41,7% it is a rounding artefact of a number the reader is comparing in
 * whole steps. Applying one rule to both gave "12,4%" beside "4,3%" and made the second look
 * more precise than it is.
 */
export function formatPercent(value: number, showPlus = false): string {
  if (!Number.isFinite(value)) return NOT_MEASURED;
  const body = `${formatDecimal(value, Math.abs(value) < 10 ? 1 : 0)}%`;
  /* R12's other half: "plus alleen bij een verandering, nooit bij een stand." Only the caller knows
     which it is, so it is a parameter. */
  return showPlus && value > 0 ? `+${body}` : body;
}

/**
 * A value on a CHART AXIS — her `aslabel()`, and the one number that carries no currency symbol.
 *
 * R12: "Aslabel: geen euroteken (dat staat bij de as)." The symbol belongs to the axis title,
 * once, not to every tick — five ticks carrying five euro signs is five times the ink for one
 * fact, and it crowds the very labels it is meant to qualify.
 *
 * ONE SHARED FUNCTION, not a `tickFormatter` per chart: five of those disagreed on the symbol, the
 * floor and the decimal separator, and abbreviating from zero labelled a 0–1200 axis "€0k · €0k · €1k".
 *
 * The floor is `ABBREVIATE_FROM`, the same constant a row figure uses, because it is the same
 * judgement: below ten thousand the digits still fit and still mean something.
 *
 * ONE NUMBER OF DECIMALS PER AXIS, her A12 of 5 October 2026: all ticks round, none ("10K, 20K");
 * one on a half, all with one ("10,0K, 12,5K"). `axis` is the axis's ticks; a label without them
 * decides for itself, and never ends in ",0K".
 */
export function formatAxisLabel(value: number, axis: readonly number[] = []): string {
  if (!Number.isFinite(value)) return NOT_MEASURED;
  const abs = Math.abs(value);
  if (abs < ABBREVIATE_FROM) {
    return coverIfAmountsCovered(
      withMinusSign(new Intl.NumberFormat(getActiveBcp47()).format(Math.round(value))),
    );
  }
  const scale = (tick: number) => abbreviation(tick, 1).scaled;
  const loose = new Intl.NumberFormat(getActiveBcp47(), { maximumFractionDigits: 1 });
  const decimals = [...(Array.isArray(axis) ? axis : []), value].some(
    (tick) =>
      Number.isFinite(tick) &&
      Math.abs(tick) >= ABBREVIATE_FROM &&
      loose.formatToParts(scale(tick)).some((part) => part.type === "fraction"),
  )
    ? 1
    : 0;
  const { scaled, unit } = abbreviation(value, decimals);
  const num = new Intl.NumberFormat(getActiveBcp47(), {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(scaled);
  /* An axis is covered with the figures it scales (#1090): the curve keeps its shape, the scale
     goes — a proportion, not an amount. */
  return coverIfAmountsCovered(withMinusSign(`${num}${unit}`));
}

/**
 * How many WHOLE DAYS from today until a date — calendar days, not elapsed time.
 *
 * Not `(then - now) / 864e5` floored, which counts 24-hour spans: at 09:00 on the 1st a consent
 * expiring on the 3rd would read two days where the calendar says three.
 *
 * Both ends are pinned to local midnight first, so the answer only changes when the date does.
 *
 * Her `toegang()` joins date and count into one Dutch string; ours returns the count only, because
 * separator, word order and plural are the reader's language (R8).
 *
 * THE INSTALLATION'S DAYS, NOT THE BROWSER'S (#1834): "today" is `installationToday()` and a stamp
 * is dated in the installation's zone (naive is UTC, `utcStamp`); a "YYYY-MM-DD" is the day it names.
 */
export function daysUntil(value: string | Date, now: Date = installationToday()): number {
  let target: Date;
  if (value instanceof Date) target = new Date(value);
  else if (/^\d{4}-\d{2}-\d{2}$/.test(value)) target = parseIsoDate(value);
  else {
    const moment = new Date(utcStamp(value));
    if (Number.isNaN(moment.getTime())) return NaN;
    target = parseIsoDate(instantIsoDate(moment));
  }
  if (Number.isNaN(target.getTime())) return NaN;
  const a = new Date(target.getFullYear(), target.getMonth(), target.getDate()).getTime();
  const b = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.round((a - b) / 864e5);
}

/**
 * A file or database SIZE — "1,4 MB", in the reader's own language.
 *
 * Not `toFixed`, which always emits a POINT ("1.4 MB" under "€ 1.234,56"); not money, so neither
 * money gate sees it.
 *
 * The unit is not translated: MB and GB are symbols, the same in all twenty-two languages.
 */
export function formatBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes)) return NOT_MEASURED;
  if (bytes < 1024) return `${formatDecimal(bytes, 0)} B`;
  if (bytes < 1024 * 1024) return `${formatDecimal(bytes / 1024, 0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${formatDecimal(bytes / (1024 * 1024), 1)} MB`;
  return `${formatDecimal(bytes / (1024 * 1024 * 1024), 1)} GB`;
}

/**
 * R18's character budget — how much reading line fits on ONE line of a card this wide.
 *
 * Her arithmetic, verbatim: at 11.5px a character averages **5.8px**, so
 *
 *     budget = (card width − 2 × horizontal padding) ÷ 5.8
 *
 * WHY AN AVERAGE AND NOT A MEASUREMENT. A real measurement needs the rendered text, which means
 * measuring after layout and re-laying out on the answer — a loop, per card, per language. The
 * average is stable enough for the decision it makes (drop a clause or keep it) and it is the
 * same number in all twenty-two languages, which a measurement would not be. Where it is wrong it
 * is wrong by one clause, and the clause it drops is the last one — the enrichment, never the
 * period.
 */
const CHAR_WIDTH_AT_READING_SIZE = 5.8;

export function readingLineBudget(cardWidth: number, horizontalPadding: number): number {
  const inner = cardWidth - 2 * horizontalPadding;
  return inner > 0 ? Math.floor(inner / CHAR_WIDTH_AT_READING_SIZE) : 0;
}

/**
 * Fit an ordered list of clauses into that budget by dropping from the BACK.
 *
 * Her rule and the reason it is a render condition rather than a design judgement: "de
 * duidingsregel is een geordende lijst zinsdelen; de renderer laat er van achteren af vallen tot
 * de rest op één regel past. Nooit inkorten aan de voorkant, nooit afbreken met een
 * beletselteken."
 *
 * The first clause always survives, even when it alone exceeds the budget. It carries the period,
 * which R18 calls a truth condition; a card that drops it shows a figure for a span it does not
 * name. A first clause that is too long is a copy problem and stays visible as one.
 */
export function fitReadingLine(clauses: (string | null | undefined | false)[], budget: number) {
  const parts = clauses.filter((c): c is string => typeof c === "string" && c.length > 0);
  if (!parts.length) return "";
  if (budget <= 0) return parts.join(" \u00B7 ");
  let out = parts[0] as string;
  for (const clause of parts.slice(1)) {
    const next = `${out} \u00B7 ${clause}`;
    if (next.length > budget) break;
    out = next;
  }
  return out;
}

/** Parse an ISO date string ("2026-05-30") as a local-midnight Date (avoids the UTC
 *  shift `new Date("2026-05-30")` would introduce). Internal helper for the date
 *  formatters below. */
export function parseIsoDate(isoDate: string): Date {
  /* Only a DATE-shaped string gets the local-midnight treatment. A full timestamp already
     carries its own time and zone, and appending "T00:00:00" to it produces Invalid Date —
     which is how one parse rule for two shapes becomes two parse rules again. */
  return /^\d{4}-\d{2}-\d{2}$/.test(isoDate) ? new Date(`${isoDate}T00:00:00`) : new Date(isoDate);
}

/**
 * A date AND a time together — "30 jul, 09:14". For "this last ran at", not for a transaction.
 *
 * Not a bare `toLocaleString()`, which follows the BROWSER'S language and prints a numeric
 * timestamp with seconds; R13 rules out a numeric month.
 *
 * Built from the two shared halves rather than a third `Intl` call, so a date reads the same here
 * as it does anywhere else, including the guard that keeps the month a NAME in the five locales
 * where `month: "short"` yields digits.
 *
 * A string is a server stamp (naive UTC) and goes through `utcStamp`; a caller holding a LOCAL
 * wall-time stamp parses it and passes the Date. `timeZone` names the clock to read: a scheduled
 * report passes the backend's (#1800); without one it is the INSTALLATION'S (#1799); an unknown
 * name falls back to the process's own clock.
 */
export function formatDateTime(
  value: string | number | Date | null | undefined,
  timeZone: string = getInstallationTimeZone(),
): string {
  if (value == null) return NOT_MEASURED;
  const d =
    value instanceof Date ? value : new Date(typeof value === "string" ? utcStamp(value) : value);
  if (Number.isNaN(d.getTime())) return NOT_MEASURED;
  if (timeZone) {
    try {
      const part = Object.fromEntries(
        new Intl.DateTimeFormat("en", {
          timeZone,
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
        })
          .formatToParts(d)
          .map(({ type, value: v }) => [type, v]),
      );
      const clock = d.toLocaleTimeString(getActiveBcp47(), {
        hour: "2-digit",
        minute: "2-digit",
        timeZone,
      });
      return `${formatDate(`${part.year}-${part.month}-${part.day}`)}, ${clock}`;
    } catch {
      // An unknown zone name: the process's clock, as without one.
    }
  }
  return `${formatDate(toIsoDate(d))}, ${formatTimeOfDay(d)}`;
}

/**
 * A COUNT, grouped in the active language — "1.284", never "1284".
 *
 * F12 applies to every figure and not only to money: a four-digit tally beside a name is read as a
 * quantity, and an ungrouped one is read one digit at a time. `Intl` with the app's locale rather
 * than a bare `toLocaleString()`, which follows the BROWSER'S language and would print an English
 * separator beside Dutch amounts. Never abbreviated: a count is small enough to say in full, and
 * "1,3K transacties" answers a question nobody asked.
 */
export function formatCount(value: number): string {
  if (!Number.isFinite(value)) return NOT_MEASURED;
  return new Intl.NumberFormat(getActiveBcp47()).format(Math.round(value));
}

/**
 * The ink of a figure that may print as the not-measured dash — her F13: the dash stands in the
 * muted ink, never in the income or the expense ink, because a dash in the expense ink reads as a
 * loss nobody measured (#1458). The test is the money formatters' own, so the ink follows what
 * prints: a measured figure keeps the ink its caller chose for it, zero included.
 */
export function measuredInk(value: number | null | undefined, ink: string): string {
  return typeof value === "number" && Number.isFinite(value) ? ink : "text-text-muted";
}

/** A clock time, in the active language — "09:14". For "this last worked at". On the
 *  installation's clock (#1799), as `formatDateTime` is; a zone the runtime does not know falls
 *  back to the process's own. */
export function formatTimeOfDay(value: number | string | Date): string {
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return NOT_MEASURED;
  try {
    return d.toLocaleTimeString(getActiveBcp47(), {
      hour: "2-digit",
      minute: "2-digit",
      timeZone: getInstallationTimeZone(),
    });
  } catch {
    return d.toLocaleTimeString(getActiveBcp47(), { hour: "2-digit", minute: "2-digit" });
  }
}

/**
 * An ABSOLUTE date — "30 jul", or "30 jul 2024" when it is not this year (R13).
 *
 * The year shows only when it is not this year. The month is a NAME, never a digit: `style:
 * "heading"` spells it out, a row abbreviates it.
 */
const PROVIDER_UID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * An IBAN in groups of four, which is how it is printed on every bank statement and how a reader
 * checks one against another.
 *
 * Shared, so the card and the table print one spelling. Normalised first: what the bank sends may
 * already carry spaces.
 */
export function groupIban(iban: string): string {
  const normalised = iban.replace(/\s+/g, "");
  /* NOT an account number, so it is not printed as one: the sync stores the provider's account uid
     in `iban` when the bank sends no IBAN, and grouped by four it would look like a number you
     could check against a statement.

     An IBAN field is unaffected: what a reader types is alphanumeric and unhyphenated, so it
     cannot pass through this shape on the way to a real IBAN. */
  if (PROVIDER_UID_RE.test(normalised)) return NOT_MEASURED;
  return normalised.replace(/(.{4})/g, "$1 ").trim();
}

export function formatDate(
  iso: string | null | undefined,
  style: "row" | "heading" = "row",
): string {
  if (!iso) return NOT_MEASURED;
  /* `parseIsoDate`, not `new Date(iso)`: a bare "YYYY-MM-DD" parses as UTC midnight, which is the
     previous day for any reader west of Greenwich. */
  const d = parseIsoDate(iso);
  if (Number.isNaN(d.getTime())) return NOT_MEASURED;
  const locale = getActiveBcp47();
  const parts: Intl.DateTimeFormatOptions = {
    day: "numeric",
    month: style === "heading" ? "long" : "short",
    // This year is the installation's (#1799), not the browser's: 31 December in Amsterdam is
    // already New Year's Day there.
    ...(d.getFullYear() === installationToday().getFullYear() ? {} : { year: "numeric" }),
  };
  const formatted = d.toLocaleDateString(locale, parts);
  /* R13: "maand voluit in een kop, afgekort in een rij, NOOIT als cijfer". `month: "short"` is a
     request, not a promise: lt, fi, cs, sk and bg answer it with a numeric date.

     So the result is CHECKED rather than trusted, and a numeric one is re-asked with the long
     month — which yields a name in all twenty-two. A reader of a language CLDR happens to write
     numerically gets a slightly longer date; they do not get the one form the rule forbids. */
  if (!carriesMonthName(formatted)) {
    return d.toLocaleDateString(locale, { ...parts, month: "long" });
  }
  return formatted;
}

/**
 * Does this rendered date still carry a month NAME? R13's one rule, in one place.
 *
 * "Kop, afgekort in een rij, NOOIT als cijfer." `month: "short"` is a request, not a promise, and
 * CLDR answers it numerically in some languages — so the result is CHECKED rather than trusted.
 *
 * One test for the rule: the short month alone (`/^\d+\.?$/`) catches lt and bg but misses cs, sk
 * and fi, so `monthLabel` uses this too.
 */
export function carriesMonthName(formatted: string): boolean {
  return /\p{L}{2,}/u.test(formatted.replace(/\d/g, ""));
}

/**
 * Put a dated series on a TIME axis and break it where nothing was measured.
 *
 * A CATEGORY axis spaces points by index, so five missing days are drawn as if nothing was missing
 * and every distance between two readings looks equal; on a net-worth line that distance is half
 * of what you read.
 *
 * So the axis gets real timestamps, and a gap takes the width it has earned.
 *
 * AND THE LINE MUST BREAK: across a hole it would draw a slope that was never measured. One
 * null-valued entry per missing day leaves recharts' line unconnected there (`connectNulls`
 * appears nowhere in this app). Nothing is drawn inside the gap.
 *
 * `step` is the series' own cadence: "day" for the net-worth snapshots, "month" for a cashflow
 * series whose buckets come from months that HAVE transactions and therefore skip the ones that
 * do not.
 */
export function withTimeGaps<T extends { date: string }>(
  points: readonly T[],
  step: "day" | "month" = "day",
): (Partial<T> & { ts: number; date: string })[] {
  if (points.length === 0) return [];
  const byDate = new Map(points.map((p) => [p.date.slice(0, step === "day" ? 10 : 7), p]));
  const out: (Partial<T> & { ts: number; date: string })[] = [];

  const cursor = parseIsoDate(points[0]!.date);
  const end = parseIsoDate(points[points.length - 1]!.date);
  while (cursor <= end) {
    const key = step === "day" ? toIsoDate(cursor) : toIsoDate(cursor).slice(0, 7);
    const found = byDate.get(key);
    out.push(
      found
        ? { ...found, ts: cursor.getTime(), date: found.date }
        : // A day that was never measured: every value stays undefined, which is what breaks the
          // line. It still occupies its own width on the axis, because it has a timestamp.
          ({ ts: cursor.getTime(), date: key } as Partial<T> & { ts: number; date: string }),
    );
    if (step === "day") cursor.setDate(cursor.getDate() + 1);
    else cursor.setMonth(cursor.getMonth() + 1);
  }
  return out;
}

/**
 * The distance at which THIS series is missing something: its own cadence, doubled.
 *
 * A net-worth snapshot is written when a SYNC RUNS, so its cadence is whatever the box did: daily,
 * monthly, or both on one history. Against a one-day cadence a monthly series is all islands and
 * draws nothing, so the threshold is read from the series itself.
 *
 * The MEDIAN, not the mean: it names the habit of a series that changed habits. Doubled, it is a
 * threshold rather than a description: two days on a daily series.
 */
export function seriesGapMs(dates: readonly string[]): number {
  const spacings: number[] = [];
  for (let i = 1; i < dates.length; i++) {
    const ms = parseIsoDate(dates[i]!).getTime() - parseIsoDate(dates[i - 1]!).getTime();
    // Only forward steps: a duplicate or an out-of-order date is not a cadence.
    if (ms > 0) spacings.push(ms);
  }
  // Nothing to read a habit from — one day is the only assumption left, and with no positive
  // spacing at all there is nothing that can exceed it either way.
  if (spacings.length === 0) return 2 * 86_400_000;
  spacings.sort((a, b) => a - b);
  /* The MIDDLE of an even count is the two middles averaged, which is the median's own
     definition and not a nicety here: taking the upper one alone let a three-point series of
     [1 day, 18 days] report 18 as the habit, so the hole it plainly had could not break. */
  const half = spacings.length >> 1;
  const median =
    spacings.length % 2 === 1 ? spacings[half]! : (spacings[half - 1]! + spacings[half]!) / 2;
  return 2 * median;
}

/**
 * The same break as `withTimeGaps`, on a series whose cadence is not known in advance.
 *
 * `withTimeGaps` fills every slot of a fixed grid, which is right when the caller knows the step:
 * a cashflow series skips the months with no transactions, and a month grid puts them back. It
 * cannot serve a series that is monthly and then daily — a day grid isolates every monthly point,
 * and a month grid collapses the daily tail into one bucket, so neither step draws the data.
 *
 * On a TIME axis the filler slots were never what gave a hole its width: `type="number"` with
 * `scale="time"` places a point by its timestamp, so the spacing is already true. The slots exist
 * only to BREAK the line. So this inserts exactly one valueless entry per hole, in the middle of
 * it, and leaves the rest of the series alone. Same visible result, no grid, any cadence.
 */
export function withMeasuredGaps<T extends { date: string }>(
  points: readonly T[],
): (Partial<T> & { ts: number; date: string })[] {
  if (points.length === 0) return [];
  const gap = seriesGapMs(points.map((p) => p.date));
  const out: (Partial<T> & { ts: number; date: string })[] = [];
  let previous: number | null = null;
  let previousCalculated = false;
  for (const point of points) {
    const ts = parseIsoDate(point.date).getTime();
    /* A CALCULATED POINT IS SAMPLED, NOT MISSED (#1559): before the first stored reading the server
       sends one point per month end, a cadence of its own and not a hole. */
    if (previous !== null && ts - previous > gap && !previousCalculated) {
      /* A REAL DATE ON THE BREAK, not an empty string: the row travels into a tooltip payload
         like any other, and a reader who lands on the hole should see the day it sits in rather
         than a blank. It carries no value, which is what leaves the line open across it. */
      const middle = previous + Math.round((ts - previous) / 2);
      out.push({ ts: middle, date: toIsoDate(new Date(middle)) } as Partial<T> & {
        ts: number;
        date: string;
      });
    }
    out.push({ ...point, ts, date: point.date });
    previous = ts;
    previousCalculated = (point as { computed?: boolean }).computed === true;
  }
  return out;
}

/**
 * The [min, max] of a series, counting only the points that were actually measured.
 *
 * A GAP IS NOT A TROUGH: `Math.min` coerces a `null` to 0 and a `NaN` makes the whole domain `NaN`.
 * The unmeasured months contribute a BREAK (`withTimeGaps`), never a height.
 *
 * Returns `null` when nothing in the series was measured, which is not a domain of [0, 0] — it is
 * a chart with nothing to draw, and the caller shows its empty state instead of an empty grid.
 */
export function measuredExtent(
  values: readonly (number | null | undefined)[],
): { min: number; max: number } | null {
  let min = Number.POSITIVE_INFINITY;
  let max = Number.NEGATIVE_INFINITY;
  for (const value of values) {
    if (typeof value !== "number" || !Number.isFinite(value)) continue;
    if (value < min) min = value;
    if (value > max) max = value;
  }
  return min === Number.POSITIVE_INFINITY ? null : { min, max };
}

/** Whole days between two local midnights — positive when `then` is in the past. */
function daysAgo(then: Date, now: Date): number {
  const a = new Date(then.getFullYear(), then.getMonth(), then.getDate()).getTime();
  const b = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.round((b - a) / 86_400_000);
}

/**
 * R13's ladder: relative for what just happened, absolute for everything else.
 *
 *   today (+ the time, when the value carries one) · yesterday · 2-7 days ago
 *   · "30 jul" older within this year · "30 jul 2024" another year
 *
 * The FUTURE is always absolute: on a bill you want "31 jul", not "in 2 days" — a date you have
 * to count forward from is not a date you can plan around.
 *
 * The relative half goes through `Intl.RelativeTimeFormat`, which is one translatable sentence
 * per language with a number in it — her own requirement, and the reason not to assemble
 * "3" + "dagen" + "terug" from three message keys across 22 locales.
 */
export function formatSmartDate(iso: string | null | undefined): string {
  if (!iso) return NOT_MEASURED;
  // A bare ISO date has no time to show; a timestamp does, and today is the one day where the
  // time is what separates two entries.
  const hasTime = /\d{2}:\d{2}/.test(iso);
  /* A BARE DATE THROUGH `parseIsoDate`, as `formatDate`: through `new Date()` it is UTC midnight,
     which `daysAgo` reads with LOCAL getters. A STAMP IS DATED ON THE INSTALLATION'S CLOCK (#2169),
     as `daysUntil` dates one (#1834), naive read as UTC: its local getters gave the browser's day,
     so a New York evening read in a UTC browser was "today 22:00" the next morning. */
  const d = hasTime ? new Date(utcStamp(iso)) : parseIsoDate(iso);
  if (Number.isNaN(d.getTime())) return NOT_MEASURED;
  const day = hasTime ? instantIsoDate(d) : iso;
  const now = installationToday(); // "today" is the installation's day (#1799)
  const days = daysAgo(parseIsoDate(day), now);
  if (days < 0 || days > 7) return formatDate(day);

  const rtf = new Intl.RelativeTimeFormat(getActiveLanguageTag(), { numeric: "auto" });
  const word = rtf.format(-days, "day"); // "today" / "yesterday" / "3 days ago"
  return days === 0 && hasTime ? `${word} ${formatTimeOfDay(d)}` : word;
}

/**
 * "just now" / "2 hours ago" / "yesterday" — an elapsed time, in the active language, on HER F7
 * LADDER (rang1/formatters.md, the owner's decision of 21 September 2026: her rungs everywhere,
 * the header included — "one way to say time"):
 *
 *     < 1 hour      just now          (`zojuist` — one word, read from the dictionary)
 *     < 24 hours    2 hours ago
 *     1 day         yesterday
 *     2–6 days      3 days ago
 *     7 days and up the date, absolute ("26 July")
 *
 * Through `Intl.RelativeTimeFormat` for every rung but the first: the alternative is twenty-two
 * translations of six strings, each with its own plural rules, to say something the platform
 * already knows in every locale the app ships. The first rung is the one word the platform does
 * not have — its zero is "now", hers is "just now" — so that word is a message (`time.justNow`).
 *
 * No seconds or minutes rung: under an hour the exact figure is noise. The boundary is SEVEN,
 * exclusive (F7: "≥ 7 dagen absoluut"); the future is always absolute, with one hour of grace for
 * a server clock that runs ahead.
 */
export function formatRelativeTime(iso: string | null | undefined): string | null {
  if (!iso) return null;
  // A bare date is a DAY and starts at local midnight; a naive server stamp is UTC (`utcStamp`).
  const stamp = utcStamp(iso);
  const then = parseIsoDate(stamp).getTime();
  if (Number.isNaN(then)) return null;
  const seconds = Math.round((then - Date.now()) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 3600) return messageOf("time.justNow") ?? "just now";
  if (seconds > 0) return formatDate(stamp);
  const rtf = new Intl.RelativeTimeFormat(getActiveLanguageTag(), { numeric: "auto" });
  // Whole rungs, floored: 1.9 hours is still "1 hour ago", and 23.9 hours never becomes a
  // "24 hours ago" that the next rung would have called yesterday.
  if (abs < 86400) return rtf.format(-Math.floor(abs / 3600), "hour");
  if (abs < 7 * 86400) return rtf.format(-Math.floor(abs / 86400), "day");
  return formatDate(stamp);
}

/** Class-name builder (clsx-lite) */
export function cn(...classes: (string | undefined | null | false)[]): string {
  return classes.filter(Boolean).join(" ");
}

/** A CALENDAR date → "2026-05-30", from its local year, month and day: the `Date` `parseIsoDate`
 *  and the pickers build for a day. An INSTANT (a stamp, "now") is read in the installation's
 *  zone instead — `instantIsoDate` and `todayIso` in `lib/dates.ts` (#1799). */
export function toIsoDate(value: Date): string {
  const yyyy = value.getFullYear();
  const mm = String(value.getMonth() + 1).padStart(2, "0");
  const dd = String(value.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

/**
 * A server stamp with its zone said: "2026-09-24T22:30:00" becomes "2026-09-24T22:30:00Z" (#1534).
 *
 * An account's `last_synced` and `updated_at` arrive NAIVE (UTC, no zone): read as local time, or
 * by their first ten characters, they are wrong around midnight. A stamp that already names its
 * zone, and a bare date, pass unchanged.
 */
export function utcStamp(stamp: string): string {
  return /T\d\d:\d\d(?::\d\d(?:\.\d+)?)?$/.test(stamp) ? `${stamp}Z` : stamp;
}

/**
 * The first day of a window of N WHOLE months ending in the current one — "the last 12 months".
 *
 * Her ruling: a span carrying the word MONTHS is made of whole months, or the label is a claim the
 * window cannot keep. One function, so no copy of the arithmetic can drift.
 *
 * `months` counts the current month as one of them: `lastWholeMonths(12)` starts on the first of
 * the month eleven back, so the window is twelve month-names long and ends today.
 */
export function lastWholeMonths(months: number, today: Date = installationToday()): string {
  return toIsoDate(new Date(today.getFullYear(), today.getMonth() - (months - 1), 1));
}

/** "2026-05" → "May 2026" (long month + year) in the active language locale. */
export function formatMonthLabel(month: string, style: "long" | "short" = "long"): string {
  const date = parseIsoDate(`${month}-01`);
  return new Intl.DateTimeFormat(getActiveBcp47(), {
    month: style === "short" ? "short" : "long",
    year: "numeric",
  }).format(date);
}

/** Format an ISO from/to range as localized "30 jul 2026" strings.
 *
 * A range names both ends explicitly, so it keeps its year even inside this one — the two dates
 * can straddle a new year, and half a range without a year is a range you have to guess at.
 * Day is `numeric`, not `2-digit`: a leading zero appears nowhere else in the app. */
export function formatRangeDates(fromDate: string, toDate: string): { from: string; to: string } {
  const formatter = new Intl.DateTimeFormat(getActiveBcp47(), {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
  return {
    from: formatter.format(parseIsoDate(fromDate)),
    to: formatter.format(parseIsoDate(toDate)),
  };
}

/**
 * What a comparison against a previous period is allowed to say — her `BOUWERSCHERM.md` §26.4.
 *
 * "Vergelijken met nul heeft geen antwoord." Her five cases, and the sentence behind each:
 *
 * | previous            | this returns   | why                                                  |
 * |---------------------|----------------|------------------------------------------------------|
 * | € 2.480,00          | `percent`      | an ordinary division                                  |
 * | € 0,00              | `undivided`    | no division possible; the absolute difference is the amount beside it, because a previous of zero makes this period's figure the difference |
 * | does not exist      | `none`         | the previous period falls outside the data            |
 * | € 0,00 → € 0,00     | `undivided`    | nothing changed and nothing to divide                 |
 * | € 84,00 → € 1.260,00| `factor` ×15   | above 999% a percentage stops being readable          |
 *
 * NEVER ∞, NEVER +100%, NEVER "new" — each of those is an invented answer to a question that has
 * none. The backend already refuses the division (`delta_pct` is null below half a cent of
 * previous); this is the other half, which is deciding what the page says instead.
 *
 * IT RETURNS A SHAPE, NOT A STRING. The words are per locale and the caller has the translator;
 * a formatter that reached for `t` here would be a second place where "geen vergelijking" is
 * spelled, and there are twenty-two of them.
 */
export type Comparison =
  | { kind: "percent"; value: number }
  | { kind: "factor"; times: number }
  | { kind: "undivided" }
  | { kind: "none" };

/** Above this, a percentage says less than a factor does. Her number.
 *  @internal Test seam (#1560): the test puts a figure on either side of it. */
export const COMPARISON_FACTOR_FROM = 999;

export function comparisonOf(
  deltaPct: number | null | undefined,
  previous: number | null | undefined,
): Comparison {
  if (previous === null || previous === undefined) return { kind: "none" };
  if (deltaPct === null || deltaPct === undefined || !Number.isFinite(deltaPct)) {
    return { kind: "undivided" };
  }
  if (deltaPct > COMPARISON_FACTOR_FROM) {
    /* +1400% IS ×15: the factor is what the figure became, not how much it added. Rounded,
       because a factor with a decimal is a percentage wearing a different hat. */
    return { kind: "factor", times: Math.round(1 + deltaPct / 100) };
  }
  return { kind: "percent", value: deltaPct };
}

/**
 * The window a printed report covers, written the way a reader reads it: `1 – 29 augustus 2026`.
 *
 * R13 forbids the `2026-08-01 – 2026-08-31` form ("nooit 2026-05-19 in de interface"); her drawing
 * of the head, running head and footer writes `1 – 29 augustus 2026`.
 *
 * `formatRange` rather than two formatted dates joined by a dash: collapsing "1 augustus 2026 –
 * 29 augustus 2026" into her form by cutting strings assumes the day comes first, which is false
 * in about half of our twenty-two locales. Intl does the collapse per locale, and it falls back to
 * the joined form where it cannot.
 *
 * `month: "long"` always yields a NAME, so this needs none of `formatDate`'s numeric-locale guard.
 */
export function formatPaperPeriod(fromDate: string, toDate: string): string {
  const from = parseIsoDate(fromDate);
  const to = parseIsoDate(toDate);
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return NOT_MEASURED;
  const formatter = new Intl.DateTimeFormat(getActiveBcp47(), {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  try {
    return formatter.formatRange(from, to);
  } catch {
    return `${formatter.format(from)} – ${formatter.format(to)}`;
  }
}

/**
 * A window in a control's shorter voice: `1 – 19 sep 2026`, the way the activity log's date-range
 * field writes it (her panel 39, second version). `formatRange` collapses the shared month and
 * year per locale, as `formatPaperPeriod` does with the long month; the short month is guarded
 * the way `formatDate` guards it — where `month: "short"` yields digits, the name is spelled out.
 */
export function formatDateRange(fromDate: string, toDate: string): string {
  const from = parseIsoDate(fromDate);
  const to = parseIsoDate(toDate);
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return NOT_MEASURED;
  const locale = getActiveBcp47();
  const probe = new Intl.DateTimeFormat(locale, { month: "short" }).format(from);
  const month = /\p{L}/u.test(probe) ? "short" : "long";
  const formatter = new Intl.DateTimeFormat(locale, { day: "numeric", month, year: "numeric" });
  try {
    return formatter.formatRange(from, to);
  } catch {
    return `${formatter.format(from)} – ${formatter.format(to)}`;
  }
}

/**
 * The same window in the footer's shorter voice: a whole calendar month becomes `augustus 2026`.
 *
 * Her drawing writes the long range in the head and the running head and the month alone under
 * the rule at the foot. That collapse is only honest when the range IS the month — a report over
 * 1–29 August is not "August", and saying so on every page would be a claim about which figures
 * it counted. So the whole-month test is exact on both ends, and anything else keeps the range.
 */
export function formatPaperPeriodShort(fromDate: string, toDate: string): string {
  const from = parseIsoDate(fromDate);
  const to = parseIsoDate(toDate);
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return NOT_MEASURED;
  const wholeMonth =
    from.getFullYear() === to.getFullYear() &&
    from.getMonth() === to.getMonth() &&
    from.getDate() === 1 &&
    to.getDate() === new Date(to.getFullYear(), to.getMonth() + 1, 0).getDate();
  if (!wholeMonth) return formatPaperPeriod(fromDate, toDate);
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long", year: "numeric" }).format(from);
}

/** Localized short/long month name — the single source for per-chart month axis
 *  labels (consistent locale + casing across widgets). Accepts a 1–12 month number,
 *  a `Date`, or an ISO `"YYYY-MM"` / `"YYYY-MM-DD"` string (parsed at local midnight
 *  to avoid the UTC shift). `short` (default) → "May", otherwise the long form. */
export function monthLabel(month: number | Date | string, short = true): string {
  let date: Date;
  if (month instanceof Date) {
    date = month;
  } else if (typeof month === "number") {
    date = new Date(2000, month - 1, 1);
  } else {
    date = parseIsoDate(month.length === 7 ? `${month}-01` : month);
  }
  /* The SAME guard `formatDate` uses (`carriesMonthName`). */
  const rendered = new Intl.DateTimeFormat(getActiveBcp47(), { month: short ? "short" : "long" })
    .format(date)
    .trim();
  if (short && !carriesMonthName(rendered)) {
    return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long" }).format(date);
  }
  return rendered;
}

/**
 * An account's balance AS A FIGURE — `NaN` when nobody measured it (#412).
 *
 * `accounts.balance` is NOT NULL on the server, so an account whose bank never reported a balance
 * still carries a number: a placeholder, not a measurement. Reading it raw is how the panel total,
 * the accounts bar and the safe-to-spend card each came to add up a figure nobody stated.
 *
 * `NaN` rather than `null`: {@link formatEur} renders it as the dash, so a row cannot quietly show
 * € 0 for "we do not know". The totals are the server's (`GET /accounts/summary`, #1850).
 *
 * AND THE SERVER'S CARD RULE (#1338). On a card or a debt the sync typed itself, a positive balance
 * is a sign the wire never established (#410), and `card_balance.measured_money` withholds it; the panel
 * added it, so a synced card at +250 raised the panel's total where the dashboard shows the dash.
 * The same threshold: above a cent's rounding residue, never on an account kept by hand.
 */
export function measuredBalance(account: {
  balance: number;
  balance_source?: "provider" | "transactions" | "user" | "transfers" | "absent" | null;
  manual_account_kind?: string | null;
  is_manual?: boolean | null;
}): number {
  if (
    (account.manual_account_kind === "card" || account.manual_account_kind === "debt") &&
    account.is_manual === false &&
    account.balance > 0.005
  ) {
    return Number.NaN;
  }
  // Fail-closed on a value this build has not been taught, fail-open on null (a row that predates
  // the field, which still counts) — the same set the server calls COUNTABLE_BALANCE_SOURCES in
  // `card_balance`; `check_paired_sets.py` compares them, and a new source value needs both.
  const source = account.balance_source;
  if (source === undefined || source === null) return account.balance;
  return source === "provider" ||
    source === "transactions" ||
    source === "user" ||
    source === "transfers"
    ? account.balance
    : Number.NaN;
}

/**
 * Which of these currencies the server cannot convert — no rate in `rates`, or one typed without
 * an ECB quote (`withoutAQuote`, #1849) — the reason behind a dash on a total.
 *
 * Her rule of 13 August: "een kastlijntje op een totaal zonder reden is een raadsel; 'koers voor
 * CHF onbekend' is een mededeling." One line, and only in this case.
 *
 * Empty when the rates have not arrived yet — nothing is missing then, the card is simply not
 * finished, and that is `useFxReady`'s business rather than this one's.
 */
export function missingRateCodes(
  currencies: readonly (string | null | undefined)[],
  rates: Record<string, number> | undefined,
  withoutAQuote: readonly string[] = [],
): string[] {
  if (!rates) return [];
  const seen = new Set<string>();
  const base = getBaseCurrency();
  for (const raw of currencies) {
    const code = (raw || base).toUpperCase();
    if (code === base) continue; // the base needs no rate, so it can never be missing one
    const rate = rates[code];
    if (!(typeof rate === "number" && rate > 0) || withoutAQuote.includes(code)) seen.add(code);
  }
  return [...seen].sort();
}
