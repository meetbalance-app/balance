/**
 * THE CARD SETTLEMENT — why paying off a credit card is not a second expense. The household is a
 * dotted line; the card payment leaves it, the settlement moves inside it, and only the first one
 * is spending.
 *
 * Hers, converted once from `SPEC/tekeningen/de-kaartafrekening.svg` (delivery of 26 August).
 * Inline rather than an `<img>` so it follows the theme; the two mechanical conversions are the
 * same as in `which-balance-counts-where.tsx` and stated there.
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
  a_card_payment_is_not_a: "A card payment is not a second expense",
  your_checking_account_and:
    "Your checking account and your credit card sit together inside a dotted line: your household. On 3 August 250 dollars leaves that household with the card, and that is the expense. On 28 August 250 dollars moves from your checking account to your credit card to settle the debt; that arrow stays inside the line and is therefore not an expense. Spending this month counts the amount once.",
  your_household: "YOUR HOUSEHOLD",
  credit_card: "Credit card",
  n250_outstanding: "−$250 outstanding",
  checking: "Checking",
  n250: "−$250",
  n28_aug_card_payment_250: "28 Aug · card payment $250",
  not_a_second_expense: "not a second expense",
  n3_aug_groceries_250: "3 Aug · groceries $250",
  this_is_the_expense: "this is the expense",
  spending_this_month_counts:
    "Spending this month counts the $250 once: on 3 Aug, when the money left your household.",
  the_card_payment_moves_money:
    "The card payment moves money between your own accounts. That is not spending, however large the amount.",
} as const;

export function TheCardSettlement() {
  return (
    <svg viewBox="0 0 700 300" role="img" aria-labelledby="kct-t kct-d" className="h-auto w-full">
      <title id="kct-t">{L.a_card_payment_is_not_a}</title>
      <desc id="kct-d">{L.your_checking_account_and}</desc>
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        }}
      >
        <text
          x="10"
          y="32"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.your_household}
        </text>
        <rect
          x="10"
          y="40"
          width="430"
          height="180"
          rx="12"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <rect
          x="234"
          y="62"
          width="186"
          height="52"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="327"
          y="84"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.credit_card}
        </text>
        <text
          x="327"
          y="100"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-expense-text, 154 72 52))",
          }}
        >
          {L.n250_outstanding}
        </text>
        <rect
          x="26"
          y="146"
          width="186"
          height="52"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="119"
          y="168"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.checking}
        </text>
        <text
          x="119"
          y="184"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n250}
        </text>
        <path
          d="M212 172H312V118"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <path
          d="M308 122l4-5 4 5"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <text
          x="326"
          y="168"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n28_aug_card_payment_250}
        </text>
        <text
          x="326"
          y="186"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.not_a_second_expense}
        </text>
        <path
          d="M420 88h160"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-outflow, 142 65 48))",
            strokeWidth: "1.3",
          }}
        />
        <path
          d="M574 84l6 4-6 4"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-outflow, 142 65 48))",
            strokeWidth: "1.3",
          }}
        />
        <text
          x="446"
          y="76"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n3_aug_groceries_250}
        </text>
        <text
          x="446"
          y="106"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.this_is_the_expense}
        </text>
        <line
          x1="10"
          y1="244"
          x2="690"
          y2="244"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="10"
          y="268"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.spending_this_month_counts}
        </text>
        <text
          x="10"
          y="290"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_card_payment_moves_money}
        </text>
      </g>
    </svg>
  );
}
