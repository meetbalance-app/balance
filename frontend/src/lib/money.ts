import { getActiveBcp47 } from "./i18n/runtime";
import { withMinusSign } from "./utils";

/**
 * The frontend half of the money core (#1846, plan #1811; the backend's is `app/core/money.py`).
 *
 * The screens add the API's amounts here (#1850): `minorOf` reads a number through its shortest
 * decimal text, `sumMinor` adds, `amountOf` hands a figure back to a formatter. An amount here is
 * a whole number of minor units (cents for EUR) with its currency, so adding is integer addition
 * and nothing rounds. `parseMinor` reads text with string and integer steps only, never a float;
 * `allocateMinor` splits a total into parts that add up to it exactly; `formatMinor` hands `Intl`
 * the decimal as text. Minor units stay within `Number.MAX_SAFE_INTEGER`; past that is an error.
 */
export interface MinorAmount {
  readonly minor: number;
  readonly currency: string;
}

/**
 * The ISO 4217 currencies whose minor unit is not a hundredth; every other code has 2. The same
 * table as the backend's `_MINOR_EXPONENTS`, and `money.test.ts` holds it to that one.
 * @internal Test seam (#1846): the test compares it with the backend's table entry for entry.
 */
export const MINOR_EXPONENTS: Readonly<Record<string, number>> = {
  BIF: 0,
  CLP: 0,
  DJF: 0,
  GNF: 0,
  ISK: 0,
  JPY: 0,
  KMF: 0,
  KRW: 0,
  PYG: 0,
  RWF: 0,
  UGX: 0,
  UYI: 0,
  VND: 0,
  VUV: 0,
  XAF: 0,
  XOF: 0,
  XPF: 0,
  BHD: 3,
  IQD: 3,
  JOD: 3,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  TND: 3,
};

/** Two amounts in different currencies met in one sum; one has to be converted first. */
export class CurrencyMismatchError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CurrencyMismatchError";
  }
}

const PLAIN_DECIMAL = /^([+-]?)([0-9]+)(?:\.([0-9]+))?$/;

/** How many decimals `currency` has (ISO 4217): 2, unless the table says 0 or 3. */
export function minorExponent(currency: string): number {
  if (!/^[A-Z]{3}$/.test(currency)) {
    throw new RangeError("a currency is a three-letter ISO 4217 code in capitals");
  }
  return MINOR_EXPONENTS[currency] ?? 2;
}

function safe(minor: number): number {
  if (!Number.isSafeInteger(minor)) {
    throw new RangeError("minor units are a whole number within Number.MAX_SAFE_INTEGER");
  }
  return minor;
}

function sameCurrency(left: MinorAmount, right: MinorAmount): MinorAmount {
  if (left.currency !== right.currency) {
    throw new CurrencyMismatchError(
      `${left.currency} and ${right.currency} do not add up without a conversion`,
    );
  }
  return right;
}

/**
 * A decimal written out ("12.34", "-0.5", as the API and a statement write it) in minor units of
 * `currency`, or null when it is not one: anything but a plain decimal (a comma, an exponent, a
 * sign of the currency), more decimals than the currency has, or more than a number holds exactly.
 * Null is "no figure", never zero. A reader's typed amount goes through `parseMoney` first.
 */
export function parseMinor(text: string, currency: string): MinorAmount | null {
  const exponent = minorExponent(currency);
  const match = PLAIN_DECIMAL.exec(text.trim());
  if (!match) return null;
  const [, sign = "", whole = "", fraction = ""] = match;
  const decimals = fraction.replace(/0+$/, "");
  if (decimals.length > exponent) return null;
  const magnitude = parseInt(whole + decimals.padEnd(exponent, "0"), 10);
  if (!Number.isSafeInteger(magnitude)) return null;
  return { minor: sign === "-" && magnitude !== 0 ? -magnitude : magnitude, currency };
}

/**
 * A number the API sent in minor units of `currency`, through its shortest text, never `* 100`.
 * More decimals than the currency has round once, half away from zero, the backend's rule. Null
 * is no figure: a withheld amount (null, NaN), or one past what a number holds exactly.
 */
export function minorOf(amount: number | null | undefined, currency: string): MinorAmount | null {
  const exponent = minorExponent(currency);
  if (typeof amount !== "number" || !Number.isFinite(amount)) return null;
  const match = PLAIN_DECIMAL.exec(plainText(amount));
  if (!match) return null;
  const [, sign = "", whole = "", fraction = ""] = match;
  const kept = fraction.slice(0, exponent).padEnd(exponent, "0");
  const magnitude = parseInt(whole + kept, 10) + ((fraction[exponent] ?? "0") >= "5" ? 1 : 0);
  if (!Number.isSafeInteger(magnitude)) return null;
  return { minor: sign === "-" && magnitude !== 0 ? -magnitude : magnitude, currency };
}

function plainText(amount: number): string {
  const text = String(amount);
  const match = /^(-?)(\d)(?:\.(\d+))?e([+-]\d+)$/.exec(text);
  if (!match) return text;
  const [, sign = "", lead = "", rest = "", power = "0"] = match;
  const point = 1 + Number(power);
  const digits = lead + rest;
  return point <= 0
    ? `${sign}0.${"0".repeat(-point)}${digits}`
    : `${sign}${digits.padEnd(point, "0")}`;
}

/** `amount` as the number a formatter takes: the decimal it is, never a float sum of parts. */
export function amountOf(amount: MinorAmount): number {
  const value = safe(amount.minor) / 10 ** minorExponent(amount.currency);
  return value === 0 ? 0 : value;
}

/** `amount` as the plain decimal it is, with every decimal its currency has: "-0.05", "1.234". */
export function decimalOf(amount: MinorAmount): string {
  const exponent = minorExponent(amount.currency);
  const digits = String(Math.abs(safe(amount.minor))).padStart(exponent + 1, "0");
  const point = digits.length - exponent;
  const text = exponent ? `${digits.slice(0, point)}.${digits.slice(point)}` : digits;
  return amount.minor < 0 ? `-${text}` : text;
}

/** The exact sum of `amounts`, all in `currency`; null the moment one is withheld (#1581). */
export function sumMinor(
  amounts: Iterable<MinorAmount | null>,
  currency: string,
): MinorAmount | null {
  let total: MinorAmount = { minor: 0, currency };
  for (const amount of amounts) {
    if (amount === null) return null;
    total = addMinor(total, amount);
  }
  return total;
}

/** `sumMinor` over numbers the API sent in `currency`, handed back as a formatter's number. */
export function sumAmounts(
  amounts: readonly (number | null | undefined)[],
  currency: string,
): number | null {
  const total = sumMinor(
    amounts.map((amount) => minorOf(amount, currency)),
    currency,
  );
  return total === null ? null : amountOf(total);
}

/** `amount` divided by a whole `divisor` above zero, rounded once, half away from zero. */
export function divideMinor(amount: MinorAmount, divisor: number): MinorAmount {
  if (!Number.isSafeInteger(divisor) || divisor <= 0) {
    throw new RangeError("a divisor is a whole number above zero");
  }
  const units = BigInt(Math.abs(safe(amount.minor))) * BigInt(2) + BigInt(divisor);
  const share = Number(units / (BigInt(2) * BigInt(divisor)));
  return { minor: amount.minor < 0 && share !== 0 ? -share : share, currency: amount.currency };
}

export function addMinor(a: MinorAmount, b: MinorAmount): MinorAmount {
  return { minor: safe(a.minor + sameCurrency(a, b).minor), currency: a.currency };
}

export function subMinor(a: MinorAmount, b: MinorAmount): MinorAmount {
  return { minor: safe(a.minor - sameCurrency(a, b).minor), currency: a.currency };
}

/**
 * `total` split in proportion to `weights`, in parts that add up to it exactly: the backend's
 * `allocate`, the same largest-remainder rule. Each part is its exact share rounded down, and the
 * units that leaves over go one each to the parts with the largest remainders; EQUAL REMAINDERS GO
 * TO THE EARLIER PART. A zero weight gets nothing; a negative total splits as its positive, each
 * part negated. Weights are whole numbers (a count, or minor units), none below zero, one above.
 */
export function allocateMinor(total: MinorAmount, weights: readonly number[]): MinorAmount[] {
  if (weights.length === 0) throw new RangeError("allocate needs at least one weight");
  if (weights.some((weight) => !Number.isSafeInteger(weight) || weight < 0)) {
    throw new RangeError("a weight is a whole number, zero or above");
  }
  const whole = weights.reduce((sum, weight) => sum + BigInt(weight), BigInt(0));
  if (whole === BigInt(0)) throw new RangeError("allocate needs a weight above zero");
  const units = BigInt(Math.abs(safe(total.minor)));
  const shares = weights.map((weight) => units * BigInt(weight));
  const parts = shares.map((share) => share / whole);
  let left = units - parts.reduce((sum, part) => sum + part, BigInt(0));
  const rest = (index: number) => (shares[index] ?? BigInt(0)) % whole;
  const order = weights.map((_, index) => index);
  order.sort((a, b) => (rest(a) === rest(b) ? a - b : rest(a) > rest(b) ? -1 : 1));
  for (const index of order) {
    if (left === BigInt(0)) break;
    parts[index] = (parts[index] ?? BigInt(0)) + BigInt(1);
    left -= BigInt(1);
  }
  return parts.map((part) => {
    const minor = Number(part);
    return { minor: total.minor < 0 && minor !== 0 ? -minor : minor, currency: total.currency };
  });
}

/**
 * `amount` in `locale`, with exactly its currency's decimals and the app's minus (U+2212, as
 * `formatEur` writes it). `Intl` gets the decimal as text, so an amount near
 * `Number.MAX_SAFE_INTEGER` keeps its last cent, which the same figure as a float would not.
 */
export function formatMinor(amount: MinorAmount, locale: string = getActiveBcp47()): string {
  const exponent = minorExponent(amount.currency);
  return withMinusSign(
    new Intl.NumberFormat(locale, {
      style: "currency",
      currency: amount.currency,
      minimumFractionDigits: exponent,
      maximumFractionDigits: exponent,
    }).format(decimalOf(amount) as `${number}`),
  );
}
