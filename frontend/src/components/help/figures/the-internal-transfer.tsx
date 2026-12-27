/**
 * THE INTERNAL TRANSFER ("Kruispost") — money moving between two accounts you own leaves one and
 * arrives in the other, and counting both sides would count the same money twice.
 *
 * Hers, converted once from `SPEC/tekeningen/de-kruispost.svg` (delivery of 26 August).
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
  a_transfer_needs_both_sides: "A transfer needs both sides",
  left_only_the_checking:
    "Left: only the checking account exists, the 250-dollar withdrawal has no other side and counts as spending; spending this month 1,430 dollars. Right: after adding the savings account both sides are linked and the amount has been taken out; spending this month 1,180 dollars.",
  the_savings_account_does_not: "THE SAVINGS ACCOUNT DOES NOT EXIST YET",
  checking: "Checking",
  n250: "−$250",
  n3_aug: "3 Aug",
  label: "?",
  no_other_side: "no other side",
  spending_this_month: "Spending this month",
  n1_430: "$1,430",
  the_250_counts_as_spending: "the $250 counts as spending",
  after_adding_the_savings: "AFTER ADDING THE SAVINGS ACCOUNT",
  checking_2: "Checking",
  n250_2: "−$250",
  moved: "moved",
  savings: "Savings",
  n250_3: "+$250",
  spending_this_month_2: "Spending this month",
  n1_180: "$1,180",
  the_250_has_been_taken_out: "the $250 has been taken out",
  balance_links_the_two_sides:
    "Balance links the two sides itself, but only once both exist. Add the savings account later,",
  and_august_s_withdrawal:
    "and August's withdrawal changes retroactively from spending into a transfer.",
  so_it_is_worth_adding_all:
    "So it is worth adding all your accounts before you look at your spending.",
} as const;

export function TheInternalTransfer() {
  return (
    <svg viewBox="0 0 700 300" role="img" aria-labelledby="krp-t krp-d" className="h-auto w-full">
      <title id="krp-t">{L.a_transfer_needs_both_sides}</title>
      <desc id="krp-d">{L.left_only_the_checking}</desc>
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        }}
      >
        <text
          x="10"
          y="12"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.the_savings_account_does_not}
        </text>
        <rect
          x="10"
          y="30"
          width="130"
          height="52"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="75"
          y="52"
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
          x="75"
          y="68"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-expense-text, 154 72 52))",
          }}
        >
          {L.n250}
        </text>
        <path
          d="M148 56h96"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="196"
          y="46"
          textAnchor="middle"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n3_aug}
        </text>
        <circle
          cx="256"
          cy="56"
          r="11"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="256"
          y="60"
          textAnchor="middle"
          fontSize="12"
          style={{ fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.label}
        </text>
        <text
          x="196"
          y="80"
          textAnchor="middle"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.no_other_side}
        </text>
        <rect
          x="10"
          y="104"
          width="290"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-fig-outflow-bg, 243 225 218))",
            stroke: "rgb(var(--c-fig-outflow-line, 205 162 148))",
            strokeWidth: "1",
          }}
        />
        <text
          x="24"
          y="126"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        >
          {L.spending_this_month}
        </text>
        <text
          x="24"
          y="148"
          fontSize="17"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.n1_430}
        </text>
        <text
          x="100"
          y="148"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_250_counts_as_spending}
        </text>
        <line
          x1="340"
          y1="0"
          x2="340"
          y2="200"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="376"
          y="12"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.after_adding_the_savings}
        </text>
        <rect
          x="376"
          y="30"
          width="126"
          height="52"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="439"
          y="52"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.checking_2}
        </text>
        <text
          x="439"
          y="68"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n250_2}
        </text>
        <path
          d="M510 56h44"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <path
          d="M550 52l6 4-6 4"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <text
          x="532"
          y="44"
          textAnchor="middle"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.moved}
        </text>
        <rect
          x="562"
          y="30"
          width="126"
          height="52"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="625"
          y="52"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.savings}
        </text>
        <text
          x="625"
          y="68"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n250_3}
        </text>
        <rect
          x="376"
          y="104"
          width="312"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-fig-outflow-bg, 243 225 218))",
            stroke: "rgb(var(--c-fig-outflow-line, 205 162 148))",
            strokeWidth: "1",
          }}
        />
        <text
          x="390"
          y="126"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        >
          {L.spending_this_month_2}
        </text>
        <text
          x="390"
          y="148"
          fontSize="17"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.n1_180}
        </text>
        <text
          x="466"
          y="148"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_250_has_been_taken_out}
        </text>
        <line
          x1="10"
          y1="200"
          x2="690"
          y2="200"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="10"
          y="228"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.balance_links_the_two_sides}
        </text>
        <text
          x="10"
          y="248"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.and_august_s_withdrawal}
        </text>
        <text
          x="10"
          y="276"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.so_it_is_worth_adding_all}
        </text>
      </g>
    </svg>
  );
}
