/**
 * AN IBAN CHECKS ITSELF, and the reader should be told before they press Add.
 *
 * A mistyped IBAN used to be discovered after submitting — the form accepted anything and the
 * failure arrived from somewhere else. The check digits are the two characters an IBAN carries for
 * exactly this purpose: they are computable here, offline, on every keystroke.
 *
 * The mod-97 rule (ISO 13616): move the first four characters to the end, replace every letter
 * with its position in the alphabet plus nine, and read the result as one long number. A valid
 * IBAN leaves a remainder of 1. The number is far past `Number.MAX_SAFE_INTEGER`, so it is taken
 * piecewise — the standard's own method, not an approximation of it.
 */
export function ibanCheckDigitsValid(raw: string): boolean {
  const iban = raw.replace(/\s+/g, "").toUpperCase();
  // 15 is the shortest in use (Norway); 34 the maximum the standard allows.
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/.test(iban)) return false;
  const rearranged = iban.slice(4) + iban.slice(0, 4);
  const digits = rearranged.replace(/[A-Z]/g, (c) => String(c.charCodeAt(0) - 55));
  let remainder = 0;
  for (const digit of digits) {
    remainder = (remainder * 10 + Number(digit)) % 97;
  }
  return remainder === 1;
}

/**
 * The bank a Dutch IBAN belongs to, from the four letters after the check digits.
 *
 * A LIST, WITH THE MAINTENANCE THAT COMES WITH IT, and for the same reason the payment-service
 * list is one: a miss fails gracefully. An unknown code simply yields no name, the line then reads
 * "check digits match" without one, and nothing is wrong — where a wrong name would be worse than
 * no name. Only NL is covered, because that is the only country whose codes this app can claim to
 * know; every other country returns null rather than guessing.
 */
const NL_BANKS: Record<string, string> = {
  ABNA: "ABN AMRO",
  ADYB: "Adyen",
  AEGO: "Aegon",
  ANDL: "Van Lanschot",
  ARSN: "Argenta",
  ASNB: "ASN Bank",
  BITS: "Bunq",
  BUNQ: "bunq",
  FVLB: "Van Lanschot",
  HAND: "Svenska Handelsbanken",
  INGB: "ING",
  KNAB: "Knab",
  KRED: "KBC",
  MOYO: "Moneyou",
  NTSB: "N26",
  RABO: "Rabobank",
  RBRB: "RegioBank",
  REVO: "Revolut",
  SNSB: "SNS",
  TRIO: "Triodos",
};

export function bankFromIban(raw: string): string | null {
  const iban = raw.replace(/\s+/g, "").toUpperCase();
  if (!iban.startsWith("NL") || iban.length < 8) return null;
  return NL_BANKS[iban.slice(4, 8)] ?? null;
}
