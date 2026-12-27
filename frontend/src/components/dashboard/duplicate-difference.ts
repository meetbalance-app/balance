import { decimalOf, parseMinor } from "@/lib/money";
import type { TransactionRead } from "@/lib/types";

/**
 * WHAT MAKES THESE TWO ROWS DIFFERENT — computed, because that is the work the app can do.
 *
 * The dialog used to show a group twice over and leave the reader to find the difference itself:
 * three lines per transaction, six lines for a pair, and the one field that actually differs
 * buried among five that do not. Her sentence for it: *"de dialoog toont nu tweemaal hetzelfde en
 * laat de gebruiker zelf het verschil zoeken. Dat is precies het werk dat de app kan doen."*
 *
 * So the group states its own answer. Either the rows are identical on every field that could
 * tell them apart — which is the alarming case, and the one that gets a warning glyph — or one
 * field differs and it is named, with its values listed literally so the reader can weigh them
 * without opening anything.
 *
 * "Every field" has to mean every field. It used to mean five display fields, which left out the
 * AMOUNT while the server pairs rows whose amounts differ by up to two cents, and left out the
 * counterparty name and the currency. A sentence that reads as an audit of the row was an audit
 * of whatever the dialog happened to draw.
 *
 * The fields are exactly those a person would compare, in the order they would look: when the
 * date differs that is the whole story, and nobody reads on to the IBAN.
 */
type DuplicateField =
  "amount" | "date" | "description" | "counterparty" | "account" | "category" | "iban" | "currency";

export type DuplicateDifference =
  | { kind: "identical" }
  /** Exactly one field differs: it is named and its values are listed, in row order. */
  | { kind: "single"; field: DuplicateField; values: string[] }
  /** More than one: they are named, and no value list — a list per field is a table, not a line. */
  | { kind: "several"; fields: DuplicateField[] };

/** The bank prefixes a description with the counterparty and a pipe; only the tail is the text. */
export function cleanDescription(raw: string | null | undefined): string {
  const value = (raw ?? "").trim();
  if (!value.includes(" | ")) return value;
  return value.split(" | ").slice(1).join(" | ").trim();
}

/**
 * An IBAN shortened to the two ends that identify it.
 *
 * Eighteen characters of account number is plumbing; the first four and the last four are what
 * distinguishes two rows, and distinguishing two rows is the entire task on this screen.
 */
export function shortIban(iban: string | null | undefined): string {
  const value = (iban ?? "").replace(/\s+/g, "");
  if (value.length <= 9) return value;
  return `${value.slice(0, 4)}…${value.slice(-4)}`;
}

/** The comparable value of one field, as the reader would see it. */
function valueOf(
  txn: TransactionRead,
  field: DuplicateField,
  labels: { account: (id: string | null) => string; category: (id: string | null) => string },
): string {
  switch (field) {
    case "amount": {
      // On the currency's own grid, in minor units through the money core (#1850): the pair
      // predicate allows a two-cent gap, so 12.50 and 12.49 have to read as different here or the
      // sentence above them is false, and so do two dinar amounts a fil apart, which `toFixed(2)`
      // wrote as one. A yen amount has no cents. A figure off its grid is written as it was sent.
      const code = (txn.currency ?? "").toUpperCase();
      const exact = /^[A-Z]{3}$/.test(code) ? parseMinor(String(txn.amount), code) : null;
      return exact === null ? String(txn.amount) : decimalOf(exact);
    }
    case "counterparty":
      return (txn.counterparty_name ?? "").trim();
    case "currency":
      return txn.currency ?? "";
    case "date":
      return txn.booking_date;
    case "description":
      return cleanDescription(txn.description);
    case "account":
      return labels.account(txn.account_id);
    case "category":
      return labels.category(txn.category_id);
    case "iban":
      return (txn.counterparty_iban ?? "").replace(/\s+/g, "");
  }
}

/* AMOUNT FIRST, and it was not in this list at all.
   "Identical on every field" was computed over five DISPLAY fields, and the server pairs rows
   whose amounts differ by up to two cents — so the alarming sentence could sit above two rows
   that are not the same payment. Counterparty and currency were missing for the same reason:
   the list was what the dialog happened to draw, not what makes two rows the same movement.
   And when the amounts differ that is the whole story, exactly as it is for the date, so it
   goes first. Two of these (account, iban) are forced equal by the query itself and can only
   ever agree; they stay because the sentence is about the ROWS, not about the search. */
const ORDER: DuplicateField[] = [
  "amount",
  "date",
  "description",
  "counterparty",
  "account",
  "category",
  "iban",
  "currency",
];

export function differenceIn(
  group: TransactionRead[],
  labels: { account: (id: string | null) => string; category: (id: string | null) => string },
): DuplicateDifference {
  const differing = ORDER.filter((field) => {
    const values = group.map((txn) => valueOf(txn, field, labels));
    return new Set(values).size > 1;
  });
  if (differing.length === 0) return { kind: "identical" };
  if (differing.length === 1) {
    const field = differing[0]!;
    return { kind: "single", field, values: group.map((txn) => valueOf(txn, field, labels)) };
  }
  return { kind: "several", fields: differing };
}

/** True when this row is the odd one out on the field the group's line names. */
export function rowDiffers(
  txn: TransactionRead,
  difference: DuplicateDifference,
  labels: { account: (id: string | null) => string; category: (id: string | null) => string },
  group: TransactionRead[],
): boolean {
  if (difference.kind !== "single") return false;
  const mine = valueOf(txn, difference.field, labels);
  const others = group.filter((other) => other.id !== txn.id);
  // "Differs" means it is not shared with every other row — with 4 dec, 5 dec, 5 dec that marks
  // all three, which is right: the reader is comparing them, not hunting one outlier.
  return others.some((other) => valueOf(other, difference.field, labels) !== mine);
}
