/**
 * WHAT CROSSED YOUR HOUSEHOLD — the five conditions a transaction has to meet before it is in
 * Income, Expenses or Cashflow, drawn as the funnel they are.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING, and it is the article's own sentence: *"Together these five
 * are the answer to 'why is my figure lower than my bank app's'. The bank counts everything that
 * crossed the account. Balance counts what crossed your household."* That is a comparison of two
 * SETS, and a table of five rows asks the reader to hold the shrinking set in their head while
 * they read it.
 *
 * THE FIRST DRAFT OF THIS DRAWING WAS GOING TO BE SOMETHING ELSE AND IT WAS FALSE. The brief in
 * `scripts/check_help_standard.py` read "the sign rule: one payment leaving, the same payment
 * refunded, and why the second is not income". Measured before drawing: a refund IS income here —
 * `budget_envelopes.py:519` says so in as many words, and the gauges' rule is purely the sign of
 * the amount. The only place a refund is kept out of income is the FORECAST, and only when
 * recurring income categories are configured (`safe-to-spend.md`). A drawing is a claim; this one
 * would have taught the opposite of the product.
 *
 * THE BARS CARRY NO NUMBERS, deliberately. The set narrows at every step and by how much depends
 * entirely on the reader's own accounts — a width with a figure beside it would be an invented
 * measurement of a household this drawing has never seen.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It is also what keeps this file inside the
 * house rule: `eslint.config.mjs` errors on JSX text containing a letter anywhere under
 * `src/components/**`, and an expression is not JSX text. The help surface is English-only by a
 * settled decision (`help-ui.ts`), so these are not i18n keys — they are the list a translator
 * would be handed on the day that decision changes.
 */
const L = {
  the_bank_counts_everything: "The bank counts everything; Balance counts your household",
  five_conditions_narrow:
    "Five conditions narrow the set. Everything that crossed the account goes in at the top; each " +
    "condition rules something out — a manual account, money moved to an IBAN you own, a matched " +
    "internal transfer, the hidden half of a merged pair, and a category excluded from totals — two " +
    "ship that way — or a single booking you took out. " +
    "What is left is what crossed your household, and that is what Income, Expenses and Cash flow " +
    "are measured on.",
  what_your_bank_counts: "WHAT YOUR BANK COUNTS",
  everything_that_crossed: "Everything that crossed the account",
  on_a_synced_account: "On an account a bank syncs, and still active",
  rules_out_manual: ["rules out everything", "on a manual account"],
  a_party_you_do_not_hold: "Paid to or from a party you do not hold",
  rules_out_own_iban: ["rules out money moved", "to an IBAN of your own"],
  not_an_internal_transfer: "Not marked an internal transfer",
  rules_out_matched: ["rules out a transfer Balance matched,", "and one you marked"],
  not_hidden_as_duplicate: "Not a row hidden as a duplicate",
  rules_out_merged: ["rules out the hidden half of a merged pair"],
  /* Her answer of 24 September: the same sieve with two ways through it, so the fifth band says
     both — not a sixth band, which would claim a sixth step in the flow. */
  category_not_excluded: "Not excluded from totals, by category or on its own",
  rules_out_excluded: ["rules out two shipped categories, and any you excluded"],
  what_crossed_your_household: "What crossed your household",
  income_expenses_cashflow: "Income · Expenses · Cash flow",
  three_cards_differ:
    "Spending pulse, Category trends and Income sources count this same set, each grouped its own way.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** One row per condition: how wide the set still is when it has passed, and what it ruled out. */
const STEPS = [
  { width: 560, rule: L.on_a_synced_account, out: L.rules_out_manual },
  { width: 488, rule: L.a_party_you_do_not_hold, out: L.rules_out_own_iban },
  { width: 430, rule: L.not_an_internal_transfer, out: L.rules_out_matched },
  { width: 396, rule: L.not_hidden_as_duplicate, out: L.rules_out_merged },
  { width: 356, rule: L.category_not_excluded, out: L.rules_out_excluded },
] as const;

const TOP = 56;
const STEP = 42;

export function WhatCrossedYourHousehold() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const bottom = TOP + STEPS.length * STEP;
  return (
    <svg viewBox="0 0 700 356" role="img" aria-labelledby="wch-t wch-d" className="h-auto w-full">
      <title id="wch-t">{L.the_bank_counts_everything}</title>
      <desc id="wch-d">{L.five_conditions_narrow}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.what_your_bank_counts}
        </text>

        {/* THE WHOLE SET, at full width. Everything below it is narrower, which is the argument. */}
        <rect
          x={0}
          y={22}
          width={620}
          height={24}
          rx={6}
          style={{
            fill: "rgb(var(--c-fig-worth-bg, 222 227 234))",
            stroke: "rgb(var(--c-fig-worth-line, 169 180 194))",
          }}
        />
        <text
          x={12}
          y={38}
          style={{ fontSize: "12px", fill: "rgb(var(--c-fig-worth, 68 83 107))" }}
        >
          {L.everything_that_crossed}
        </text>

        {STEPS.map((step, i) => {
          const y = TOP + i * STEP;
          return (
            <g key={step.rule}>
              <rect
                x={0}
                y={y}
                width={step.width}
                height={24}
                rx={6}
                style={{
                  fill: "rgb(var(--c-bg-elevated, 240 236 227))",
                  stroke: "rgb(var(--c-border, 227 222 210))",
                }}
              />
              <text
                x={12}
                y={y + 16}
                style={{ fontSize: "12px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
              >
                {step.rule}
              </text>
              {/* WHAT THIS STEP TOOK OUT, in the gap the bar left behind — so the sentence sits
                  exactly where the set got smaller instead of in a column of its own. */}
              {/* ON TWO LINES WHERE THE GAP IS NARROW (#1827): the first three ran past the frame's
                  right edge, to 770, 723 and 723 of 700, measured in Chromium. */}
              <text
                x={step.width + 12}
                y={step.out.length > 1 ? y + 9 : y + 16}
                style={{ fontSize: "10.5px", fill: muted }}
              >
                {step.out.map((line, n) => (
                  <tspan key={line} x={step.width + 12} dy={n === 0 ? 0 : 12}>
                    {line}
                  </tspan>
                ))}
              </text>
            </g>
          );
        })}

        <rect
          x={0}
          y={bottom}
          width={356}
          height={32}
          rx={8}
          style={{
            fill: "rgb(var(--c-fig-safe-bg, 222 230 220))",
            stroke: "rgb(var(--c-fig-safe-line, 168 184 166))",
          }}
        />
        <text
          x={12}
          y={bottom + 21}
          style={{
            fontSize: "12.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-safe, 63 86 66))",
          }}
        >
          {L.what_crossed_your_household}
        </text>
        <text
          x={368}
          y={bottom + 21}
          style={{ fontSize: "11.5px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.income_expenses_cashflow}
        </text>

        <text x={0} y={bottom + 50} style={{ fontSize: "10.5px", fill: muted }}>
          {L.three_cards_differ}
        </text>
      </g>
    </svg>
  );
}
