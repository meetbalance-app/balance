/**
 * The ONE list of kinds a reader can give a manual account.
 *
 * It exists because the set drifted twice in a week, both times the same way: a surface grew its
 * own private copy of the list, and the copy aged. The settings picker gained Creditcard (#413)
 * while the dashboard create form kept two; the statement-import picker kept two as well; the
 * settings section's inline duplicate form kept two until it was deleted outright. A kind that
 * exists in one picker and not another is not a smaller feature — it forces the reader to create
 * the account WRONG (as spendable checking money) and repair it somewhere else.
 *
 * Every surface that lets a reader CHOOSE a kind renders this array. Labels stay per-surface —
 * the panel form and the import dialog speak in different registers — but the SET is this one.
 */
// Order is meaning: her picker ruling keeps the known rows in their known places and puts the
// new kind LAST. The token is "broker" — her own id in the picker drawing, deliberately NOT
// "investment": the net-worth trace's `sum_investments` step and the entries endpoint's
// `investment` leg both mean the Investment TABLE. One word, one meaning per word.
// "debt" (#1021, owner's decision of 12 September 2026): a loan or mortgage account, its balance
// money owed — the kind the sync gives a bank's LOAN/MGLD/ODFT account, and one the reader can
// choose for a loan they keep by hand. Last, per the same ruling.
export const MANUAL_ACCOUNT_KINDS = ["savings", "checking", "card", "broker", "debt"] as const;

export type ManualAccountKind = (typeof MANUAL_ACCOUNT_KINDS)[number];

/**
 * The kinds a LINKED account can be given: the manual list, and after it the payment service
 * (#1395, the owner's decision of 24 September 2026) — an account such as PayPal that holds no
 * money and pays every purchase from the bank. Linked only, and that is the rule rather than a gap:
 * the matcher pairs a service's payment with the bank line that funded it, and a hand-kept
 * account's rows are outside the figures that pairing corrects. Last, per her picker ruling.
 */
export const ACCOUNT_KINDS = [...MANUAL_ACCOUNT_KINDS, "payment_service"] as const;

export type AccountKind = (typeof ACCOUNT_KINDS)[number];

/**
 * Does this kind's value move without a transaction? The designer's gate for the ageing stand
 * (#416): modelled as a PROPERTY rather than a kind check at the call sites, so a future kind
 * with the same property — a savings account that accrues its own interest, say — inherits the
 * treatment without a second rule. Today the broker is the only member.
 */
export function movesWithoutTransaction(kind: string | null | undefined): boolean {
  return kind === "broker";
}
