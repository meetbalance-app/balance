import type { QuestionRead } from "@/lib/types";
import { getActiveBcp47, getActiveLanguageTag } from "@/lib/i18n/runtime";
import { formatWholeCurrency, parseIsoDate } from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";

type T = (key: string, vars?: Record<string, string | number>) => string;

// The bank writes the country of a card payment abroad as ISO alpha-3 ("Land: ESP"); the browser's
// own country names need alpha-2. The countries a Dutch card is most often used in, and every
// euro country — anything else is shown as its code, which is still correct.
const ALPHA3: Readonly<Record<string, string>> = {
  AUT: "AT",
  BEL: "BE",
  BGR: "BG",
  CHE: "CH",
  CYP: "CY",
  CZE: "CZ",
  DEU: "DE",
  DNK: "DK",
  ESP: "ES",
  EST: "EE",
  FIN: "FI",
  FRA: "FR",
  GBR: "GB",
  GRC: "GR",
  HRV: "HR",
  HUN: "HU",
  IRL: "IE",
  ISL: "IS",
  ITA: "IT",
  LTU: "LT",
  LUX: "LU",
  LVA: "LV",
  MLT: "MT",
  NOR: "NO",
  POL: "PL",
  PRT: "PT",
  ROU: "RO",
  SVK: "SK",
  SVN: "SI",
  SWE: "SE",
  TUR: "TR",
  USA: "US",
  MAR: "MA",
  THA: "TH",
  JPN: "JP",
  CAN: "CA",
  AUS: "AU",
  MEX: "MX",
  ARE: "AE",
};

export function countryName(alpha3: string): string {
  const alpha2 = ALPHA3[alpha3.toUpperCase()];
  if (!alpha2) return alpha3;
  try {
    return new Intl.DisplayNames([getActiveLanguageTag()], { type: "region" }).of(alpha2) ?? alpha3;
  } catch {
    return alpha3;
  }
}

function dayMonth(iso: string): string {
  return parseIsoDate(iso).toLocaleDateString(getActiveBcp47(), { day: "numeric", month: "long" });
}

export function monthYear(iso: string): string {
  return parseIsoDate(iso).toLocaleDateString(getActiveBcp47(), { month: "long", year: "numeric" });
}

/** The trip's own sentence in the serif line: "6 transactions in Barcelona, 3 to 9 June. A trip?" */
export function tripLine(q: QuestionRead, t: T): string {
  if (!q.trip) return q.party;
  const sentence = t("questions.trip.question", {
    count: q.rows,
    city: q.party,
    start: dayMonth(q.trip.start),
    end: dayMonth(q.trip.end),
  });
  return `${sentence} ${t("questions.trip.ask")}`;
}

/** ONE LINE OF FACTS under the name (her brief of 25 September 2026, §3): "98 transactions ·
 *  € 313 together · received, € 1 to € 9 each", "paid" for money out, neither when unknown.
 *  One payment reads "paid €12"; payments of one size say "{amount} each". A trip ends on its
 *  country. Every amount goes through a sentence: the line is prose, never a column. */
export function factsLine(q: QuestionRead, t: T, country?: string): string {
  const cur = q.currency ?? getBaseCurrency();
  const way = q.direction === "in" ? "In" : "Out";
  const parts = [t("questions.nextRows", { count: q.rows })];
  if (q.amount_total !== null && (q.rows > 1 || country)) {
    parts.push(t("questions.together", { amount: formatWholeCurrency(q.amount_total, cur) }));
  }
  if (country) {
    parts.push(country);
    return parts.join(" · ");
  }
  if (q.rows === 1 && q.amount_total !== null) {
    parts.push(
      t(`questions.fact${way}Single`, { amount: formatWholeCurrency(q.amount_total, cur) }),
    );
  } else if (q.amount_min !== null && q.amount_max !== null) {
    parts.push(
      q.amount_max - q.amount_min > 0.005
        ? t(`questions.fact${way}Range`, {
            min: formatWholeCurrency(q.amount_min, cur),
            max: formatWholeCurrency(q.amount_max, cur),
          })
        : t(`questions.fact${way}Each`, { amount: formatWholeCurrency(q.amount_max, cur) }),
    );
  } else if (q.direction !== null) {
    parts.push(t(`questions.fact${way}`));
  }
  return parts.join(" · ");
}
