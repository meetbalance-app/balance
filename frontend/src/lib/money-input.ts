import { getActiveBcp47 } from "./i18n/runtime";
import { getBaseCurrency } from "./installation-region";
import { minorExponent } from "./money";

/**
 * Reading and writing an amount a person types.
 *
 * THERE WERE TWO OF THESE, and finding that out is the point. `parseBalanceInput` has protected the
 * account-balance fields since the manual-accounts work — it is a text input with its own parser,
 * and it does the comma correctly. The measurement for #574 looked for `type="number"` and
 * therefore could not see it: I classified on the SHAPE of the control rather than on what it
 * holds, which is the same mistake that missed `Threshold (€)` for having `step="any"`. Twice, in
 * one measurement.
 *
 * So this is one parser now, and `parseBalanceInput` calls it.
 */

/**
 * Reading an amount a person typed (#574).
 *
 * WHAT THIS REPLACES. Fourteen fields were `<input type="number">`, which hands the browser the
 * decision about what a valid number is — and in every browser that is a POINT. A reader typing
 * `1250,50` saw their comma in the box and the handler received an empty string: the comma was
 * discarded before any of our code ran. Dutch and German both type commas and both are launch
 * markets. Every `replace(",", ".")` in a submit path was therefore dead code that looked like
 * care.
 *
 * WHY THE LOCALE IS NOT THE ANSWER ON ITS OWN, which is the trap this function exists to avoid.
 * "Dutch means comma-is-decimal" is true about FORMATTING and false about typing: people paste,
 * people use a numeric keypad that emits a point, people copy a figure out of a bank export. A
 * Dutch reader typing `1250.50` under a comma-is-decimal rule would get 125050 — a silent
 * hundred-fold error on a money path, which is worse than the empty string this replaces.
 *
 * So the separator is read from the NUMBER, not from the language, and the locale is consulted
 * only for the one case where the number genuinely cannot say: a single separator with exactly
 * three digits after it. `1.250` is 1250 to a Dutch reader and 1.25 to an English one, and no
 * amount of parsing settles that — only the language can, and it is the last resort rather than
 * the first.
 */

/** Everything that is not a digit, a minus, a separator or a bracket: currency signs, spaces, NBSP,
 *  thin spaces. A letter never gets this far — `parseMoney` refuses it first. */
const NOISE = /[^\d,.()-]/g;

/** The character this locale uses between the whole part and the fraction.
 *  @internal Test seam (#1560): the test pins the separator per locale. */
export function localeDecimalSeparator(locale: string): "," | "." {
  try {
    const parts = new Intl.NumberFormat(locale).formatToParts(1.1);
    const found = parts.find((part) => part.type === "decimal")?.value;
    return found === "," ? "," : ".";
  } catch {
    return ".";
  }
}

/**
 * The amount a reader meant, or null when they have not typed one yet.
 *
 * Null is "no figure", never zero: a field that turns an unreadable string into 0 is how a holding
 * came to count as €0 in net worth (#565). The caller decides what to do with nothing.
 */
export function parseMoney(raw: string, locale = "en"): number | null {
  // A LETTER IS AN ERROR, NOT NOISE (the owner, 24 September 2026). Stripping it read her own
  // example "5.000,0O" as 5000 and "1O0" as 10: a typo became a different amount, saved without a
  // word. Currency signs and spaces are still noise; any letter makes the amount unreadable.
  if (/\p{L}/u.test(raw)) return null;
  // THE MINUS THIS APP PRINTS (U+2212) IS A MINUS. It was noise here, so a figure copied from a
  // card, "−6,40", came back as +6,40: the sign flipped without a word.
  // So is an EN DASH (U+2013, #1576), which a word processor makes of a typed minus: as noise, an
  // en-dashed 5 came back as +5 the same way.
  let cleaned = raw.replace(/[−–]/g, "-").replace(NOISE, "").trim();
  // BRACKETS ARE A MINUS (#1576), as every importer reads them (`parse_statement_amount`): an
  // accountant's "(12,50)" is minus 12,50, and as noise here it was plus 12,50. A bracket anywhere
  // else is a typo, refused like a letter.
  const bracketed = cleaned.startsWith("(") && cleaned.endsWith(")");
  if (bracketed) cleaned = cleaned.slice(1, -1);
  if (/[()]/.test(cleaned) || !cleaned || !/\d/.test(cleaned)) return null;

  const commas = (cleaned.match(/,/g) ?? []).length;
  const points = (cleaned.match(/\./g) ?? []).length;

  let decimal: "," | "." | null = null;

  if (commas && points) {
    // Both present, so one of them groups and the other divides — and the one that divides is
    // always the LAST, in every convention there is. `1.250,50` and `1,250.50` are both 1250.50.
    decimal = cleaned.lastIndexOf(",") > cleaned.lastIndexOf(".") ? "," : ".";
  } else if (commas > 1 || points > 1) {
    // Repeated, so it groups: `1.250.000` has no fraction at all. IN THREES, as the importers read
    // it (#1576): "12,5,0" is a typo, and read as grouping it was saved as 1250.
    const [head, ...groups] = cleaned.replace(/^-/, "").split(commas > 1 ? "," : ".");
    if (!/^\d{1,3}$/.test(head ?? "") || groups.some((group) => !/^\d{3}$/.test(group))) {
      return null;
    }
    decimal = null;
  } else if (commas === 1 || points === 1) {
    const separator: "," | "." = commas === 1 ? "," : ".";
    const after = cleaned.length - cleaned.lastIndexOf(separator) - 1;
    if (after === 3) {
      // THE ONE AMBIGUOUS SHAPE, and the only place the language gets a vote. `1.250` is 1250 in
      // Dutch and 1.25 in English; the digits cannot say which.
      decimal = localeDecimalSeparator(locale) === separator ? separator : null;
    } else {
      // One or two digits after it is a fraction; none or more than three is one too (`1250,` is
      // half-typed, `1.2345` is a rate rather than a grouping).
      decimal = separator;
    }
  }

  const normalised =
    decimal === null
      ? cleaned.replace(/[,.]/g, "")
      : cleaned.replace(decimal === "," ? /\./g : /,/g, "").replace(decimal, ".");

  const value = Number(normalised);
  if (!Number.isFinite(value)) return null;
  return bracketed ? -value : value;
}

/**
 * A BALANCE BEING TYPED, in the reader's own notation — and the two halves of that one control
 * have to agree.
 *
 * The field was seeded with `toFixed(2)`, which always writes a POINT, while the parser beside it
 * goes out of its way to accept a COMMA: a Dutch reader was shown "1234.50" in a field that
 * expects "1234,50". No grouping separator, deliberately — R12: an input carries no thousands
 * point, because it is a value being edited and not a figure being read.
 *
 * Two decimals always, including on zero. "0" is a count; "0,00" is money, and this field only
 * ever holds money.
 *
 * THE CURRENCY'S DECIMALS, NOT ALWAYS TWO (#1906): a dinar balance of 1.234 opened as "1.23", and
 * saving the field unchanged stored 1.23. A yen balance opens in whole yen. The base's grid when
 * the caller names no currency.
 */
export function formatBalanceInput(value: number, currency: string = getBaseCurrency()): string {
  const code = currency.toUpperCase();
  const decimals = /^[A-Z]{3}$/.test(code) ? minorExponent(code) : 2;
  return new Intl.NumberFormat(getActiveBcp47(), {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
    useGrouping: false,
  }).format(value);
}

/**
 * A STORED FIGURE PUT BACK IN A FIELD (#1576): in the reader's own decimal sign, with every digit
 * it has, and empty for nothing stored. The other half of `parseMoney`, which reads it back.
 *
 * `String(n)` always writes a point, and `parseMoney` reads a point before exactly three digits the
 * way the reader's language does: in Dutch "1.234" is a thousand two hundred and thirty-four. So a
 * quantity of 1,234 went back into its field as "1.234" and was saved as 1234 on every save of its
 * row, changed or not, and so was any stored figure with three decimals. No grouping (R12) and no
 * rounding: the field holds a value being edited, and a rounded seed would be saved as another
 * figure.
 */
export function formatNumberInput(figure: number | null | undefined): string {
  if (figure == null) return "";
  const plain = String(figure);
  return localeDecimalSeparator(getActiveBcp47()) === "," ? plain.replace(".", ",") : plain;
}

/**
 * Kept as the name its callers know, and now one line: `parseMoney` is the same rule with the
 * ambiguous `1.250` case settled and grouping separators handled, which this never did.
 */
export function parseBalanceInput(raw: string): number | null {
  return parseMoney(raw, getActiveBcp47());
}
