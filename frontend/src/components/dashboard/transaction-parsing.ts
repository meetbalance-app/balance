import type { TransactionRead } from "@/lib/types";

// ── Transaction parsing helpers ──────────────────────────────────────────────

/** Safe deep accessor for string values inside raw_payload. */
function rawStr(raw: Record<string, unknown> | null | undefined, ...path: string[]): string | null {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  let cur: any = raw;
  for (const key of path) {
    if (cur == null || typeof cur !== "object" || Array.isArray(cur)) return null;
    cur = cur[key];
  }
  return typeof cur === "string" && cur.trim() ? cur.trim() : null;
}

/**
 * Strip machine-generated tokens from a remittance omschrijving string.
 * Removes: pure-hex tokens ≥6 chars, IBAN patterns, pure-numeric tokens ≥6 chars,
 * and long tokens with a very low vowel density (e.g. KSGDV7HJMTQTN3G62U).
 * Preserves readable Dutch/English words like "Afscheid", "Kostgeld", "facturatie".
 */
function stripMachineTokens(raw: string): string {
  return raw
    .split(/\s+/)
    .filter((token) => {
      if (!token) return false;
      // IBAN pattern: 2 uppercase letters + 2 digits + alphanumeric (any length)
      if (/^[A-Z]{2}\d{2}[A-Z0-9]{4,}$/.test(token)) return false;
      // Pure hex tokens ≥ 6 chars (SHA256 fragments, UUIDs, etc.)
      if (token.length >= 6 && /^[0-9a-f]+$/i.test(token)) return false;
      // Pure numeric tokens ≥ 6 chars (order IDs, transaction references)
      if (token.length >= 6 && /^\d+$/.test(token)) return false;
      // Uppercase prefix (1-4 chars) + pure hex suffix ≥ 8 chars
      // e.g. "RSM019e8c8a9b0a7662a3802823d3970baf", "V01260330049"
      if (/^[A-Z]{1,4}[0-9a-f]{8,}$/.test(token)) return false;
      // Long tokens with very low vowel density: machine-generated IDs
      // e.g. "KSGDV7HJMTQTN3G62U"
      if (token.length >= 8) {
        const vowels = (token.match(/[aeiou]/gi) ?? []).length;
        if (vowels / token.length < 0.1) return false;
      }
      return true;
    })
    .join(" ")
    .trim();
}

/** Safe array-of-strings accessor for raw_payload fields. */
function rawStrArr(raw: Record<string, unknown> | null | undefined, key: string): string[] {
  if (!raw) return [];
  const val = raw[key];
  if (!Array.isArray(val)) return [];
  return val.filter((x): x is string => typeof x === "string");
}

/**
 * Parse SEPA remittance_information parts into labeled fields.
 * The bank truncates each line at ~35 chars and continues on the next line;
 * continuation lines that don't start with a known label are concatenated.
 */
function parseRemittance(parts: string[]): {
  paymentType: string | null;
  omschrijving: string | null;
  kenmerk: string | null;
  machtiging: string | null;
  incassant: string | null;
} {
  const LABELS = [
    "SEPA ",
    "IBAN: ",
    "BIC: ",
    "Naam: ",
    "Omschrijving: ",
    "Kenmerk: ",
    "Machtiging: ",
    "Incassant: ",
  ];
  // Merge continuation lines (truncated mid-word by the bank)
  const merged: string[] = [];
  for (const part of parts) {
    const isLabel = LABELS.some((l) => part.startsWith(l)) || merged.length === 0;
    if (isLabel) merged.push(part.trim());
    else merged[merged.length - 1] += part.trim();
  }

  const firstPart = merged[0] ?? "";
  let paymentType: string | null = null;
  if (firstPart.includes("iDEAL")) paymentType = "iDEAL";
  else if (firstPart.match(/Periodiek/i)) paymentType = "Periodiek";
  else if (firstPart.match(/Incasso/i)) paymentType = "Incasso";
  else if (firstPart.match(/Overboeking/i)) paymentType = "Overboeking";
  else if (firstPart.match(/Acceptgiro/i)) paymentType = "Acceptgiro";

  let omschrijving: string | null = null;
  let kenmerk: string | null = null;
  let machtiging: string | null = null;
  let incassant: string | null = null;

  for (const part of merged) {
    if (part.startsWith("Omschrijving: ")) {
      omschrijving = part.slice("Omschrijving: ".length).trim() || null;
    } else if (part.startsWith("Kenmerk: ") && !part.includes("NOTPROVIDED")) {
      kenmerk = part.slice("Kenmerk: ".length).trim() || null;
    } else if (part.startsWith("Machtiging: ")) {
      machtiging = part.slice("Machtiging: ".length).trim() || null;
    } else if (part.startsWith("Incassant: ")) {
      incassant = part.slice("Incassant: ".length).trim() || null;
    }
  }
  return { paymentType, omschrijving, kenmerk, machtiging, incassant };
}

/** Map bank_transaction_code description to a short human badge. */
function paymentBadgeFromCode(desc: string | null): string | null {
  if (!desc) return null;
  const d = desc.toUpperCase();
  if (d.includes("IDEAL")) return "iDEAL";
  if (d.includes("POS")) return "PIN";
  if (d.includes("ATM")) return "ATM";
  if (d.includes("PERIODICAL")) return "Periodiek";
  if (d.includes("DIRECT DEBIT") || d.includes("SDD")) return "Incasso";
  if (d.includes("SCT") || d.includes("TRANSFER")) return "Overboeking";
  return null;
}

type BEAFields = {
  isBea: boolean;
  cardMethod: string | null;
  merchantName: string;
  pasNr: string | null;
  location: string | null;
};

/**
 * Parse BEA (PIN purchase) or GEA (ATM) counterparty_name into structured fields.
 * Format: "BEA, Apple Pay | MERCHANT NAME,PAS301 | NR:xxx | CITY"
 */
function parsePinTxn(raw: string): BEAFields | null {
  if (!/^(BEA|GEA),/.test(raw)) return null;
  const parts = raw.split(" | ");
  const isBea = raw.startsWith("BEA,");
  const cardMethod = (parts[0] ?? "").replace(/^(?:BEA|GEA),\s*/, "").trim() || null;
  const merchantRaw = parts[1] ?? "";
  const pasMatch = merchantRaw.match(/,PAS(\d+)$/);
  const pasNr = pasMatch?.[1] ?? null;
  let merchantName = merchantRaw.replace(/,PAS\d+$/, "").trim();
  // Strip payment-terminal brand prefixes (CCV*, etc.)
  merchantName = merchantName.replace(/^[A-Z]{2,4}\*/, "");
  // Title-case (bank sends in ALL CAPS)
  merchantName = merchantName.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
  // Last part is city/location unless it starts with NR:
  const lastPart = parts[parts.length - 1]?.trim() ?? "";
  const location = lastPart && !lastPart.startsWith("NR:") ? lastPart : null;
  return { isBea, cardMethod, merchantName, pasNr, location };
}

function extractLocationFromRawPayload(
  raw: Record<string, unknown> | null | undefined,
): string | null {
  const candidates = [
    rawStr(raw, "city"),
    rawStr(raw, "transaction_city"),
    rawStr(raw, "merchant_city"),
    rawStr(raw, "location_city"),
    rawStr(raw, "location", "city"),
    rawStr(raw, "merchant", "city"),
    rawStr(raw, "creditor", "address", "town_name"),
    rawStr(raw, "debtor", "address", "town_name"),
    rawStr(raw, "creditor", "postal_address", "town_name"),
    rawStr(raw, "debtor", "postal_address", "town_name"),
  ];

  for (const candidate of candidates) {
    if (candidate) {
      return candidate;
    }
  }
  return null;
}

export type TxnDisplayInfo = {
  displayName: string;
  paymentBadge: string | null;
  secondaryLine: string | null;
  cardMethod: string | null;
};

export type TxnDetailExtras = {
  txnDate: string | null;
  balanceAfter: number | null;
  bankTxnCode: string | null;
  kenmerk: string | null;
  machtiging: string | null;
  incassant: string | null;
  location: string | null;
  cardMethod: string | null;
  pasNr: string | null;
};

/** Derive display-relevant info for the table row. */
/**
 * The payment badge, in the reader's language.
 *
 * It lived in `transaction-table.tsx` behind an underscore, which in this codebase means "not
 * called" — and it WAS called, one line down. The prefix was the whole finding: a reviewer read
 * it as dead, and looked for the badges being untranslated in twenty-two languages.
 *
 * They were not, on the table. They were in the detail drawer, which read the same field straight
 * off `parseTxnDisplay` and printed the bank's Dutch literal: a German reader saw "Überweisung" on
 * the row and "Zahlungsart: Overboeking" one click later. It sits beside the parser both surfaces
 * already import, so there is one translation of one string rather than one per surface.
 */
export function translateBadge(badge: string, t: (key: string) => string): string {
  switch (badge) {
    case "Overboeking":
      return t("transactions.badgeTransfer");
    case "Periodiek":
      return t("transactions.badgePeriodic");
    case "Incasso":
      return t("transactions.badgeDirectDebit");
    case "Acceptgiro":
      return t("transactions.badgeAcceptgiro");
    default:
      return badge;
  }
}

export function parseTxnDisplay(txn: TransactionRead): TxnDisplayInfo {
  const raw = txn.raw_payload;
  const primaryText = txn.counterparty_name ?? txn.description ?? "";
  const normalizedCounterparty = txn.merchant_clean_name ?? txn.counterparty_name;

  // BEA/GEA: counterparty_name IS the raw card-payment descriptor
  const pinInfo = parsePinTxn(primaryText);
  if (pinInfo) {
    return {
      displayName: normalizedCounterparty ?? (pinInfo.merchantName || primaryText),
      paymentBadge: pinInfo.isBea ? "PIN" : "ATM",
      secondaryLine: pinInfo.location,
      cardMethod: pinInfo.cardMethod,
    };
  }

  // SEPA: counterparty_name is already clean; parse description for human text
  const remParts = rawStrArr(raw, "remittance_information");
  const fallbackParts = (txn.description ?? "").split(" | ").filter(Boolean);
  const { paymentType, omschrijving } = parseRemittance(remParts.length ? remParts : fallbackParts);

  const codeDesc = rawStr(raw, "bank_transaction_code", "description");
  const badge = paymentType ?? paymentBadgeFromCode(codeDesc);

  // Clean the omschrijving for secondary display: strip machine tokens
  let secondaryLine: string | null = null;
  if (omschrijving) {
    const cleaned = stripMachineTokens(omschrijving);
    if (cleaned.length > 2) secondaryLine = cleaned;
  }

  return {
    displayName: normalizedCounterparty ?? txn.description ?? "-",
    paymentBadge: badge,
    secondaryLine,
    cardMethod: null,
  };
}

/** Derive extra fields for the detail panel from raw_payload. */
export function parseTxnDetails(txn: TransactionRead): TxnDetailExtras {
  const raw = txn.raw_payload;
  const primaryText = txn.counterparty_name ?? txn.description ?? "";
  const pinInfo = parsePinTxn(primaryText);

  const remParts = rawStrArr(raw, "remittance_information");
  const fallbackParts = (txn.description ?? "").split(" | ").filter(Boolean);
  const { kenmerk, machtiging, incassant } = parseRemittance(
    remParts.length ? remParts : fallbackParts,
  );

  const txnDate = rawStr(raw, "transaction_date");
  const balAfterStr = rawStr(raw, "balance_after_transaction", "amount");
  const balanceAfter = balAfterStr ? parseFloat(balAfterStr) : null;
  const bankTxnCode = rawStr(raw, "bank_transaction_code", "description");

  return {
    // Only show txnDate when it differs from booking_date (e.g. weekend purchases)
    txnDate: txnDate && txnDate !== txn.booking_date ? txnDate : null,
    balanceAfter: balanceAfter != null && !isNaN(balanceAfter) ? balanceAfter : null,
    bankTxnCode,
    kenmerk,
    machtiging,
    incassant,
    location: pinInfo?.location ?? extractLocationFromRawPayload(raw),
    cardMethod: pinInfo?.cardMethod ?? null,
    pasNr: pinInfo?.pasNr ?? null,
  };
}

/* Words that identify nothing on their own: a rule built on one of these matches half the ledger.
   Ported from the backend's own discriminating-keyword filter so both ends agree about what
   counts as a word rather than a label. */
const RULE_CANDIDATE_STOPWORDS = new Set([
  "naam",
  "omschrijving",
  "iban",
  "valutadatum",
  "kenmerk",
  "machtiging",
  "incassant",
  "betaling",
  "overboeking",
  "sepa",
  "algemeen",
  "periode",
  "datum",
  "bedrag",
  "factuur",
  "notaprovisie",
  "abonnement",
  "termijn",
]);

/**
 * THE OTHER THING A RULE COULD MATCH ON, measured rather than guessed.
 *
 * "Create a categorisation rule" prefilled the counterparty and nothing else, so a person whose
 * counterparty is a PERSON got "everything from this person" — which is almost never what they
 * meant. A tester wanted the description instead (the pocket-money words his transfers carried:
 * 182 hits on his ledger, exactly right) and only found it by pressing Test.
 *
 * This returns the OTHER candidate, so the screen can offer both with their real match counts and
 * let the reader see the difference instead of the app guessing at it. Two properties matter:
 *
 *  - IT MUST BE A SUBSTRING OF `description`. The chip the row already draws is a derived string
 *    — wrapped lines are joined and machine tokens deleted — and 58.9% of them do not appear
 *    verbatim in the column a rule is tested against. A rule built from one of those matches
 *    nothing. So this reads the literal "Omschrijving:" segment instead.
 *  - IT MUST LOOK LIKE WORDS. Banks wrap mid-word at ~35 characters, which is how "Apri", "Nove"
 *    and "PAYP" end up looking like candidates; a fragment shorter than five letters, or one that
 *    is only a label, is not offered at all. Returning null is a real answer — then the reader is
 *    simply shown the counterparty, which is right for 98.5% of rows.
 */
export function descriptionRuleCandidate(txn: TransactionRead): string | null {
  const description = txn.description ?? "";
  const segment = description
    .split(" | ")
    .find((part) => part.trim().toLowerCase().startsWith("omschrijving:"));
  if (!segment) return null;

  const body = segment.slice(segment.indexOf(":") + 1).trim();
  // The ORIGINAL token is what goes into the candidate, and a stripped copy is only what decides
  // whether it counts as a word: joining the stripped forms would drop the punctuation between
  // them and the result would no longer be a substring of the column a rule is tested against.
  const words: string[] = [];
  for (const token of body.split(/\s+/)) {
    const word = token.replace(/[^\p{L}\p{N}]/gu, "");
    if (!word) break;
    if (!/^\p{L}/u.test(word)) break;
    if (word.length < 3) break;
    if (RULE_CANDIDATE_STOPWORDS.has(word.toLowerCase())) break;
    words.push(token);
    if (words.length === 3) break;
  }
  if (!words.length) return null;

  const candidate = words.join(" ");
  // Five letters is the floor: below it a bank's mid-word wrap ("Apri", "Nove") reads as a word.
  if (candidate.replace(/\s/g, "").length < 5) return null;
  // The whole point of reading the literal segment — if it is not in there, a rule cannot find it.
  if (!description.includes(candidate)) return null;
  return candidate;
}
