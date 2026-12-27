import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { CalcStep, FigureTrace } from "@/lib/types";
import { getBaseCurrency } from "@/lib/installation-region";

/**
 * THE LEDGER INSIDE A FIGURE'S PANEL, IN THE READER'S OWN LANGUAGE.
 *
 * `CalcStep.label` is English, always. The schema has said so since the trace was designed — the
 * field's own description reads *"Human-readable English summary of the step; rendered as data
 * until trace labels are localized"* — and `op` is described as *"Stable operation code for this
 * step … for client-side labelling"*. The mechanism was specified with the schema and never built,
 * so a Dutch reader opening a Dutch figure met "Sum of 4 active account balance(s)".
 *
 * NO BACKEND CHANGE WAS NEEDED FOR THE CODES, because they were already there. What the backend
 * did have to give up is the two values that existed ONLY inside an English sentence — the month in
 * "Income booked in 2026-09" and the category name in "Groceries budget". A translated sentence
 * cannot recover a value baked into another language's wording, so those now travel in `detail`.
 *
 * WHY THE KEY IS (figure, op) AND NOT op. Measured across all 37 construction sites: **`op` alone
 * is not unique.** `income` names both "Income booked in 2026-09" (ready-to-assign) and "Total
 * income for the period" (cashflow); `budgeted` names both "Budgeted across 12 envelope(s)" and
 * "Already allocated to envelopes"; `rounding_adjustment` appears six times with four different
 * sentences. Keying on `op` alone would have put one of each pair's words under the other's
 * number — the exact failure this whole panel exists to avoid.
 *
 * A STEP WITH NO ENTRY FALLS BACK TO ITS ENGLISH `label`, deliberately. A figure whose steps are
 * not yet phrased still shows a correct ledger in English rather than a key, a blank or a guess;
 * `figure-steps.test.ts` holds the reverse direction — every entry here must name a message that
 * `en.json` actually has.
 */

/** What a step resolves to: an i18n key plus the values its message interpolates. */
export interface StepMessage {
  key: string;
  vars: Record<string, string | number>;
}

/** An ISO day as the reader writes it. The raw string is returned when it is not one, rather than
 *  an "Invalid Date" — a ledger line may be plain, never wrong. */
function formatDay(iso: string): string {
  const parsed = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return iso;
  return new Intl.DateTimeFormat(getActiveBcp47(), { day: "numeric", month: "long" }).format(
    parsed,
  );
}

/** `detail` is `Record<string, unknown>`; read one field as a string without widening the type. */
function detailString(step: CalcStep, field: string): string | null {
  const value = (step.detail as Record<string, unknown> | null | undefined)?.[field];
  return typeof value === "string" ? value : null;
}

/**
 * Exact (spec_version, op) pairs. The spec version rather than the figure id: it is what the trace
 * carries in the field the panel already reads, and figures that share a version share their steps
 * by construction — `cashflow.v1` covers income, expenses and cashflow, and all three build their
 * ledger in the same function.
 */
const EXACT: Record<string, string> = {
  // net_worth.v1 — one step per class of thing you own or owe. All take {count}.
  "net_worth.v1|sum_accounts": "sumAccounts",
  "net_worth.v1|sum_investments": "sumInvestments",
  "net_worth.v1|sum_crypto": "sumCrypto",
  "net_worth.v1|sum_manual_assets": "sumManualAssets",
  "net_worth.v1|subtract_manual_liabilities": "subtractManualLiabilities",

  // cashflow.v1 — the two totals, and the fallback when the per-currency split is unavailable.
  "cashflow.v1|income": "totalIncome",
  "cashflow.v1|expenses": "totalExpenses",

  // safe_to_spend.v2 — v1's two legs and, when there is a card, what is open on it (#1824).
  "safe_to_spend.v2|buffer": "buffer",
  "safe_to_spend.v2|upcoming_bills": "upcomingBills",
  "safe_to_spend.v2|card_balances_due": "cardBalancesDue",
  "safe_to_spend.v2|rounding_adjustment": "roundingOperands",
  /* THE DEGRADED CASHFLOW PATH, and these two exist to beat the `income_` / `expense_` prefix
     rules below rather than to add a sentence. When the per-currency breakdown is unavailable the
     backend collapses the legs into `income_total` / `expense_total` (`services/cashflow.py`), and
     those start with the prefixes — so the rule sliced the suffix off as a CURRENCY CODE and the
     panel read "Sum of N TOTAL transactions, converted to euros". A wrong sentence, not a missing
     one. EXACT is consulted before PREFIXED, so naming them here is the whole fix.

     `totalIncome` / `totalExpenses` rather than two new keys: they already exist in all 22
     languages and say exactly what this step is. The backend's English label appends "(per-currency
     breakdown unavailable)", which is a diagnosis of the SERVER's state, not something the reader
     needs in the sentence — the figure is still the period's total either way. */
  "cashflow.v1|income_total": "totalIncome",
  "cashflow.v1|expense_total": "totalExpenses",

  // buffer.v1 — and the debits the bank has not booked yet, off the balance at once (#2005).
  "buffer.v1|buffer_total": "bufferNoBreakdown",
  "buffer.v1|unbooked_debits": "unbookedDebits",

  // category_spend.v1
  "category_spend.v1|categorized": "categorized",
  "category_spend.v1|uncategorized": "uncategorized",

  // budget_board.v1 — the board's three macro legs.
  "budget_board.v1|opening": "carriedInAcross",
  "budget_board.v1|budgeted": "budgetedAcross",
  "budget_board.v1|spent": "spentAcross",
  "budget_board.v1|rounding_adjustment": "roundingEnvelopes",

  /* ready_to_assign.v3 — THREE legs since 10 September 2026: what is on the accounts on the
     peildatum, minus what is in envelopes, minus what the envelopes are SHORT. v2 had two, because
     the pool became a stock (B2); the third arrived with the designer's ruling that an envelope in
     the red is money already off the account and may not be offered again. It appears only where
     there is a shortfall, so an ordinary month still shows two legs and a rounding line. A fourth,
     what the envelopes put aside kept, appears the same way (#1955).

     (v1's five legs were the monthly flow's own terms, three of them written by a close nothing
     reads any more. The version moves with the quantity — one spec version per quantity, which is
     the rule this file's own header states.) */
  "ready_to_assign.v3|accounts": "onAccountsOn",
  "ready_to_assign.v3|envelopes": "inEnvelopesAcross",
  "ready_to_assign.v3|overspent": "overspentNotOnOffer",
  "ready_to_assign.v3|put_aside": "keptPutAside",
  "ready_to_assign.v3|rounding_adjustment": "rounding",
  /* THE SAME OP AGAIN. `budget_close.v1` is the one a reader reaches on the envelope board, so a
     Dutch reader saw translated `env_*` rows with an English "Rounding adjustment" beneath them.
     (`budget_total.v1` and `budgeted_spent.v1` had entries here too, until #1255 took the two
     figures off the wire — the Budgets card reads the board's Spent instead.) */
  "budget_close.v1|rounding_adjustment": "rounding",
  // budget_spent.v1 — the board's Spent gauge (#1255): one `env_<category_id>` step per envelope
  // (the prefix rule below names them) and the same rounding line.
  "budget_spent.v1|rounding_adjustment": "rounding",

  // The four shared "this could not be computed" ops, from figure_trace.py itself. They can
  // appear under ANY figure, which is why they are matched on op alone further down as well.
  "": "",
};
delete EXACT[""];

/** Ops that mean the same thing whatever figure they turn up under (`schemas/figure_trace.py`). */
const ANY_FIGURE: Record<string, string> = {
  fx_rate_missing: "fxRateMissing",
  card_sign_unestablished: "cardSignUnestablished",
  balance_never_measured: "balanceNeverMeasured",
  amount_unreadable: "amountUnreadable",
};

/**
 * Ops whose suffix is data: `buffer_chf`, `income_eur`, `sum_investments_usd`,
 * `env_cat_groceries`.
 *
 * THE EUR STEP GETS ITS OWN SENTENCE, and that is not fussiness. Every per-currency step ends
 * "converted to euros" — which for the EUR step describes a conversion that did not happen. This
 * panel exists to explain arithmetic, so a line claiming a step the calculation never took is the
 * one thing it may not print. The backend already writes two different English labels here for the
 * same reason; this keeps the pair.
 *
 * LONGEST PREFIX FIRST: `sum_investments_` must be tested before anything shorter could shadow it.
 */
const PREFIXED: {
  prefix: string;
  message: string;
  /** Used instead of `message` when the step's currency is the base, where nothing was converted. */
  euroMessage?: string;
  carries: "currency" | "categoryName";
}[] = [
  {
    prefix: "sum_investments_",
    message: "investmentsPerCurrency",
    euroMessage: "investmentsPerCurrencyEur",
    carries: "currency",
  },
  {
    prefix: "buffer_",
    message: "bufferPerCurrency",
    euroMessage: "bufferPerCurrencyEur",
    carries: "currency",
  },
  {
    prefix: "income_",
    message: "cashflowPerCurrency",
    euroMessage: "cashflowPerCurrencyEur",
    carries: "currency",
  },
  {
    prefix: "expense_",
    message: "cashflowPerCurrency",
    euroMessage: "cashflowPerCurrencyEur",
    carries: "currency",
  },
  // `budget_<id>` and `spent_<id>` were the steps of `budget_total.v1` and `budgeted_spent.v1`;
  // no trace emits them since #1255. `env_<id>` is the board's, on `budget_close.v1` and
  // `budget_spent.v1`.
  { prefix: "env_", message: "categoryPlain", carries: "categoryName" },
];

/**
 * The message for one step, or `null` to keep the English label.
 *
 * `trace` rather than a bare spec version, because a step's meaning is only fixed by the figure it
 * belongs to — see the collisions in this file's header.
 */
export function stepMessage(
  trace: FigureTrace,
  step: CalcStep,
  /**
   * `useCategoryName()`'s resolver, when the caller is a component that has one to give.
   *
   * A RESOLVER RATHER THAN A NAME, because this module is not a component and cannot call a hook.
   * `useCategoryName` returns `(id, fallback) => string` for exactly this reason. Optional, so the
   * unit test and any non-React caller keep the server's English name.
   */
  resolveName?: (id: string, fallback: string) => string,
): StepMessage | null {
  const shared = ANY_FIGURE[step.op];
  if (shared) {
    return { key: `figures.step.${shared}`, vars: { count: step.count } };
  }

  const exact = EXACT[`${trace.spec_version}|${step.op}`];
  if (exact) {
    const vars: Record<string, string | number> = { count: step.count };
    const month = detailString(step, "month");
    if (month) vars.month = month;
    /* THE PEILDATUM, AND IT IS THE ONE THING THIS STEP SAYS THAT IS NOWHERE ELSE ON THE SCREEN.
       On a past month the accounts figure is not today's balance, and only this line says which
       day it belongs to. Formatted here rather than on the server for the same reason the month
       above travels as data: the server has no locale. */
    const asOf = detailString(step, "as_of");
    if (asOf) vars.as_of = formatDay(asOf);
    return { key: `figures.step.${exact}`, vars };
  }

  for (const rule of PREFIXED) {
    if (!step.op.startsWith(rule.prefix)) continue;
    if (rule.carries === "currency") {
      /* The code is the op's own suffix, upper-cased — `detail.native_currency` is absent on the
         base's step, which is exactly the one a reader sees most. */
      const code = step.op.slice(rule.prefix.length).toUpperCase();
      if (!code) return null;
      const message =
        code === getBaseCurrency() && rule.euroMessage ? rule.euroMessage : rule.message;
      return { key: `figures.step.${message}`, vars: { count: step.count, currency: code } };
    }
    /* THE NAME IS LOOKED UP BY ID, and only falls back to what the backend sent. `op` is
       `env_<category_id>`, so the id is already
       here — while `detail.category_name` is the DATABASE name, English on every install because
       that is what the seeded categories are called. `categoryNames.<id>` has held the translation
       in all 22 locale files all along; this ledger was one of the surfaces not asking.

       A NAME IS STILL NEVER GUESSED. When the backend did not send one the English label is the
       only place it exists, and a message with an empty {name} would be a sentence about nothing —
       so the step keeps its English line instead. */
    const fallback = detailString(step, "category_name");
    if (!fallback) return null;
    const categoryId = step.op.slice(rule.prefix.length);
    const name = categoryId && resolveName ? resolveName(categoryId, fallback) : fallback;
    return { key: `figures.step.${rule.message}`, vars: { count: step.count, name } };
  }

  return null;
}
