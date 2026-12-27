/**
 * Figures the app knows are incomplete, and where the reason is written down (#550).
 *
 * ONE SHARED FORM, NOT A WARNING PER PLACE. Four numbers on screen are made wrong by a known,
 * documented limitation, and in all four the app shows the number and says nothing while the help
 * explains it in full. Repairing them one at a time produces four differently worded warnings in
 * four components — which is exactly how the two budget surfaces came to disagree about 100%
 * (#532). So the sentence and its explanation live here, once, and every surface reads the same
 * entry.
 *
 * THE SHAPE IS NOT NEW, and that is deliberate: it is `CardUnconverted`'s, and the designer's own
 * rule behind it — "a dash on a total with no reason is a puzzle; 'rate for CHF unknown' is a
 * message". A muted clause beside the figure, plus the way to the full answer. The only thing added
 * here is the second half: the help is right, complete, and reachable from nowhere.
 *
 * A LIMITATION CANNOT BE DECLARED WITHOUT BOTH HALVES. `known-limits.test.ts` fails when an entry
 * names a message key no locale carries, or a help page the catalogue does not have. That is what
 * stops this from becoming a list of ids nobody can read — the failure mode of every registry.
 */
export interface KnownLimit {
  /** i18n key for the one clause shown beside the figure. */
  key: string;
  /** Help page id — must exist in the catalogue. */
  page: string;
  /**
   * The section on that page, without the `#`.
   *
   * The clause beside the figure is one sentence; the reason is a paragraph, and dropping the
   * reader at the top of an article that documents three other things leaves them to find it.
   * Optional, because a short page IS its own section — and a wrong anchor is worse than none,
   * so it is named only where the paragraph has one.
   */
  section?: string;
}

/* NOT EXPORTED: `KNOWN_LIMIT_BY_ID` below is the same object under the type that can be read, and
   knip counts two exports of one value as a duplicate. The const form stays here because the id
   union is derived from it. */
const KNOWN_LIMITS = {
  /**
   * A mortgage or loan payment lowers net worth by the whole payment.
   *
   * No column links a transaction to a `ManualAsset`, so the bank balance moves by the full amount
   * and the debt stays where it was: net worth falls by €1,000 when only the interest was spent.
   * Interest and principal are separated nowhere. The help says it outright — "Balance has no idea
   * what interest is."
   */
  loanPaymentIsWholeAmount: {
    key: "knownLimit.loanPayment",
    page: "big-events",
    section: "interest",
  },

  /**
   * Broker cash counted twice (#440).
   *
   * Money sits as cash on a hand-kept broker account, the purchase never reaches Balance, and the
   * `Investment` row adds the same money again. Net worth counts it twice for as long as it is left
   * that way, and nothing checks.
   */
  brokerCashCountedTwice: { key: "knownLimit.brokerCash", page: "brokers-and-investments" },

  /**
   * Buying a house is an ordinary expense.
   *
   * A €280,000 purchase is one outgoing transaction, and it lands in the averages, the burn rate,
   * the buffer runway and the forecast unless it is filed in a category flagged as excluded.
   */
  largePurchaseIsAnExpense: { key: "knownLimit.largePurchase", page: "big-events" },

  /**
   * A crypto wallet address leaves the machine (#554).
   *
   * The address is what the price lookup is keyed on, so it goes out with the request. That is how
   * the feature works and it is not a defect — but it is the one permanent identifier of the
   * operator's that leaves the box, and saying so belongs on the screen rather than only in the
   * manual.
   */
  walletAddressLeavesTheBox: {
    key: "knownLimit.walletAddress",
    page: "brokers-and-investments",
    // Eight headings on that page, three of them about other settings topics. The wallet is the
    // fifth, and this clause is about the wallet.
    section: "setting-crypto",
  },

  /**
   * A hand-kept card whose balance is only its repayments (#594).
   *
   * Nothing syncs a card you keep by hand, so its purchases never arrive. Record the monthly
   * repayments and the balance climbs with every one of them, while the spending they settled is
   * nowhere — so the figure is not what you owe, and net worth carries it as money held.
   *
   * The state, not an amount: this card is hand-kept, its balance stands above zero, and no expense
   * has EVER been recorded on it. No threshold — a euro bound would fire on a legitimately
   * prepaid card and miss a small one, and a caveat that cries too often is one nobody reads.
   */
  cardBalanceIsOnlyRepayments: { key: "knownLimit.cardRepayments", page: "credit-cards" },
} as const satisfies Record<string, KnownLimit>;

export type KnownLimitId = keyof typeof KNOWN_LIMITS;

/**
 * The same table, widened to `KnownLimit`.
 *
 * The literal above is `as const` so the id union is exact — which is what makes a typo in a
 * `CardCaveat` call a failed build — but that also narrows each entry to its OWN shape, so an
 * entry carrying no `section` has no such property to read and `{ key, page, section }` does not
 * compile. Anything READING the table uses this view; anything deriving a type uses the const one.
 * Same split, and for the same reason, as `SETTINGS_TOPIC_LIST` beside the settings register.
 */
export const KNOWN_LIMIT_BY_ID: Record<KnownLimitId, KnownLimit> = KNOWN_LIMITS;
