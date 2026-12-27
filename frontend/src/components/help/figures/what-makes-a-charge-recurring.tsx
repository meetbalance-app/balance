/**
 * WHAT MAKES A CHARGE RECURRING — three repeats near the same day of the month before Balance
 * marks it. Her caption says "the default" rather than "always", because measured it is three by
 * default, two on a strong hint and one when the bank's own SEPA data already says recurring
 * (`services/recurring_expenses.py`).
 *
 * Hers, converted once from `SPEC/tekeningen/patroon-voor-terugkerend.svg`. Inline rather than an
 * `<img>`; conversions stated in `which-balance-counts-where.tsx`.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It is also what keeps this file inside the
 * house rule: `eslint.config.mjs` errors on JSX text containing a letter anywhere under
 * `src/components/**`, and an expression is not JSX text. The help surface is English-only by a
 * settled decision (`help-ui.ts`), so these are not i18n keys — they are the list a translator
 * would be handed on the day that decision changes.
 *
 * `title` is the drawing's accessible name and `desc` its long description; both are referenced by
 * `aria-labelledby`, so a screen reader gets the whole lesson without seeing the picture.
 */
const L = {
  usually_three_charges_not: "Usually three charges, not one, earn the recurring label",
  a_12_99_euro_charge_repeats:
    "A $12.99 charge repeats near the second of the month for three months running. By default Balance waits for three repeats before marking it recurring, though a strong bank-provided signal can shorten that to one or two.",
  the_pattern_that_earns_a: "THE PATTERN THAT EARNS A LABEL",
  n12_99: "$12.99",
  jul_2: "Jul 2",
  n12_99_2: "$12.99",
  aug_2: "Aug 2",
  n12_99_3: "$12.99",
  sep_2: "Sep 2",
  recurring: "Recurring",
  the_same_amount_near_the:
    "The same amount, near the same day, repeating — that's usually what earns the label.",
  three_repeats_is_the_default:
    "Three repeats is the default; a clear signal from your bank can shorten that to one or two.",
} as const;

export function WhatMakesAChargeRecurring() {
  return (
    <svg viewBox="0 0 700 162" role="img" aria-labelledby="rec-t rec-d" className="h-auto w-full">
      <title id="rec-t">{L.usually_three_charges_not}</title>
      <desc id="rec-d">{L.a_12_99_euro_charge_repeats}</desc>
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        }}
      >
        <text
          x="20"
          y="14"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.the_pattern_that_earns_a}
        </text>
        <line
          x1="60"
          y1="70"
          x2="640"
          y2="70"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <circle cx="160" cy="70" r="4" style={{ fill: "rgb(var(--c-fig-outflow, 142 65 48))" }} />
        <text
          x="160"
          y="54"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n12_99}
        </text>
        <text
          x="160"
          y="88"
          textAnchor="middle"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.jul_2}
        </text>
        <circle cx="350" cy="70" r="4" style={{ fill: "rgb(var(--c-fig-outflow, 142 65 48))" }} />
        <text
          x="350"
          y="54"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n12_99_2}
        </text>
        <text
          x="350"
          y="88"
          textAnchor="middle"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.aug_2}
        </text>
        <circle cx="540" cy="70" r="4" style={{ fill: "rgb(var(--c-fig-outflow, 142 65 48))" }} />
        <text
          x="540"
          y="54"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n12_99_3}
        </text>
        <text
          x="540"
          y="88"
          textAnchor="middle"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.sep_2}
        </text>
        <line
          x1="540"
          y1="52"
          x2="540"
          y2="30"
          style={{ stroke: "rgb(var(--c-fig-outflow, 142 65 48))", strokeWidth: "1.2" }}
        />
        <rect
          x="495"
          y="8"
          width="90"
          height="21"
          rx="10.5"
          style={{
            fill: "rgb(var(--c-fig-outflow-bg, 243 225 218))",
            stroke: "rgb(var(--c-fig-outflow-line, 205 162 148))",
            strokeWidth: "1",
          }}
        />
        <text
          x="540"
          y="22"
          textAnchor="middle"
          style={{
            fontSize: "9.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.recurring}
        </text>
        <line
          x1="20"
          y1="102"
          x2="680"
          y2="102"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="20"
          y="124"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.the_same_amount_near_the}
        </text>
        <text
          x="20"
          y="144"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.three_repeats_is_the_default}
        </text>
      </g>
    </svg>
  );
}
