/**
 * landing-bank-routes — whether a landing sentence that ties the bank sync to Europe names the other
 * route too. Imported by `check_landing_render.mjs`; held by `backend/tests/test_landing_bank_routes.py`.
 *
 * WHY THIS EXISTS. Since the worldwide version (#1898) no sentence may tie the bank sync to Europe
 * alone: one that names the sync and Europe names the second route as well. Until #1858 that meant
 * the word SimpleFIN. The owner's tagline of 1 October 2026 names the countries instead — "bank
 * sync in Europe, the UK, the US and Canada" — and no provider, so the countries count too. Its
 * first form took the US or Canada anywhere in the sentence, which passed "bank sync across Europe;
 * statement import in Canada": a sentence that ties the sync to Europe and names a country for
 * something else. So the countries count only as ONE LIST that opens with Europe and holds both of
 * the second route's countries, the US and Canada, with nothing but other countries between them.
 */

/** Per language: the word the list opens with, the countries it may hold, its "and", and the two
 *  countries the second route (SimpleFIN Bridge) reaches. */
const LISTS = {
  en: { europe: "Europe", countries: ["the UK", "the US", "Canada"], and: "and", route: ["the US", "Canada"] },
  nl: { europe: "Europa", countries: ["het VK", "de VS", "Canada"], and: "en", route: ["de VS", "Canada"] },
  de: { europe: "Europa", countries: ["Großbritannien", "den USA", "Kanada"], and: "und", route: ["den USA", "Kanada"] },
};

/** True when `sentence` names SimpleFIN, or lists Europe and then both of the second route's countries. */
export function namesTheOtherRoute(locale, sentence) {
  if (/SimpleFIN/.test(sentence)) return true;
  const l = LISTS[locale];
  if (!l) throw new Error(`landing_bank_routes: no country list for the locale ${locale}`);
  const country = `(?:${l.countries.join("|")})`;
  const list = new RegExp(`\\b${l.europe}(?:(?:,\\s*|,?\\s+${l.and}\\s+)${country}(?![\\p{L}\\p{N}]))+`, "gu");
  return [...sentence.matchAll(list)].some(([found]) => l.route.every((c) => found.includes(c)));
}
