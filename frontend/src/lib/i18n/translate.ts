/**
 * The translation itself, outside the React tree.
 *
 * The provider's `t` and a server route share it: `/render/workbook-labels` writes a scheduled
 * workbook's words in the schedule's language (#1790), and a route cannot call into `context.tsx`,
 * which is a client module. The resolution chain, the plural and the interpolation are the
 * provider's, moved here unchanged.
 */

import { FALLBACK_LOCALE, LOCALE_META, SOURCE_LOCALE, type Locale } from "./locales";
import { MESSAGES } from "./messages";
import type { TVars } from "./types";

function lookup(locale: Locale, key: string): unknown {
  const dict = MESSAGES[locale];
  if (!dict) return undefined;
  return key.split(".").reduce<unknown>((node, part) => {
    if (node && typeof node === "object" && part in (node as Record<string, unknown>)) {
      return (node as Record<string, unknown>)[part];
    }
    return undefined;
  }, dict);
}

/** First non-undefined value along the fallback chain. */
export function resolve(locale: Locale, key: string): unknown {
  const chain: Locale[] = [locale, FALLBACK_LOCALE, SOURCE_LOCALE];
  for (const loc of chain) {
    const value = lookup(loc, key);
    if (value !== undefined) return value;
  }
  return undefined;
}

/**
 * Names that must NEVER take a thousands separator. Everything else numeric does.
 *
 * The first version of this formatted `{count}` and nothing else, and the designer asked the
 * right question about it: is this the only place a number reaches a sentence without passing
 * the formatter? It was not. `transactions.duplicatesShownOf` puts two counts in one sentence,
 * and both of those run into four figures on real data; `settings.rules.testMatches` reads
 * "{count} of {total} transactions match" and would have formatted one half of one sentence
 * and not the other. A rule that names the ONE placeholder it trusts leaves that open for every
 * placeholder minted afterwards.
 *
 * So the rule is inverted: a number in a sentence is a quantity unless it is one of these four,
 * where a separator would be a defect — a year is not 2.026, a version is not 1.2, and a day and
 * a month never reach four figures in the first place. Grouping is invisible below a thousand,
 * so every other name is safe by construction rather than by audit.
 *
 * Money is a different matter and this does not cover it: a bare number under `{amount}` would
 * come out grouped but still without its currency, so amounts go through formatEur at the call
 * site. Two chips were doing exactly that and are fixed with this.
 */
const NEVER_GROUPED = new Set(["year", "version", "day", "month"]);

function interpolate(template: string, vars: TVars | undefined, bcp47: string): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name) => {
    if (!(name in vars)) return match;
    const v = vars[name];
    return typeof v === "number" && !NEVER_GROUPED.has(name) ? v.toLocaleString(bcp47) : String(v);
  });
}

/** One message in `locale`: the `_plural` sibling when `count` is not 1, interpolated; the key
 *  itself when no locale along the chain has it. */
export function translate(locale: Locale, key: string, vars?: TVars): string {
  let resolveKey = key;
  if (vars && typeof vars.count === "number" && Number(vars.count) !== 1) {
    if (resolve(locale, `${key}_plural`) !== undefined) resolveKey = `${key}_plural`;
  }
  const value = resolve(locale, resolveKey);
  if (typeof value === "string") return interpolate(value, vars, LOCALE_META[locale].bcp47);
  return key;
}
