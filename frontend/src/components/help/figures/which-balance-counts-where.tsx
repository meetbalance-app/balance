/**
 * WHICH BALANCE COUNTS WHERE — the account balance, Safe to spend and what you are worth, side by
 * side, so the reader can see that three different figures over the same money are three different
 * questions rather than a disagreement.
 *
 * Hers, converted once from `SPEC/tekeningen/welk-saldo-telt-waar-mee.svg` (delivery of 26 August).
 * INLINE AND NOT AN `<img>`, which is the one requirement she calls non-negotiable: `var(--c-…)`
 * does not resolve inside an `<img>`, so the drawing would stop following the theme.
 *
 * Two conversions, both mechanical and both stated because they make this file differ from hers:
 * every `var(--c-x, #HEX)` became `rgb(var(--c-x, R G B))` — this repo stores a colour as a bare
 * triple, and a triple in a plain `fill:` is not a colour — and every label moved into `L` below.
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
  which_balance_counts_where: "Which balance counts where",
  seven_blocks_showing_what:
    "Seven blocks showing what you have. Three bands below show which blocks count towards your account balances, towards Safe to spend, and towards your net worth. Spending this month sits apart, as an arrow that leaves the drawing.",
  what_you_have: "WHAT YOU HAVE",
  checking: "Checking",
  linked: "linked",
  savings: "Savings",
  not_spendable: "not spendable",
  broker_cash: "Broker cash",
  the_cash_side: "the cash side",
  investments: "Investments",
  not_an_account: "not an account",
  house: "House",
  not_an_account_2: "not an account",
  mortgage: "− Mortgage",
  debt: "debt",
  card_debt: "− Card debt",
  still_to_pay: "still to pay",
  three_buckets_over_the_same: "THREE BUCKETS OVER THE SAME THINGS",
  your_account_balances: "Your account balances",
  only_what_is_an_account: "only what is an account",
  safe_to_spend: "Safe to spend",
  already_spoken_for: "− already spoken for",
  accounts_minus_what_is: "accounts, minus what is promised",
  net_worth: "Net worth",
  everything_including_what_is: "everything, including what is not an account, minus the debts",
  one_flow_not_a_bucket: "ONE FLOW, NOT A BUCKET",
  spending_this_month: "Spending this month",
  leaves_your_household: "leaves your household",
  money_between_your_own:
    "Money between your own accounts does not cross that dotted line — that is moving, not spending.",
  the_widths_say_nothing_about:
    "The widths say nothing about amounts. This drawing is about what is and is not inside a figure.",
} as const;

export function WhichBalanceCountsWhere() {
  return (
    <svg viewBox="0 0 700 356" role="img" aria-labelledby="sld-t sld-d" className="h-auto w-full">
      <title id="sld-t">{L.which_balance_counts_where}</title>
      <desc id="sld-d">{L.seven_blocks_showing_what}</desc>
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
          {L.what_you_have}
        </text>
        <rect
          x="10"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="56"
          y="46"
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
          x="56"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.linked}
        </text>
        <rect
          x="108"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="154"
          y="46"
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
          x="154"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.not_spendable}
        </text>
        <rect
          x="206"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="252"
          y="46"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.broker_cash}
        </text>
        <text
          x="252"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_cash_side}
        </text>
        <rect
          x="304"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="350"
          y="46"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.investments}
        </text>
        <text
          x="350"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.not_an_account}
        </text>
        <rect
          x="402"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="448"
          y="46"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.house}
        </text>
        <text
          x="448"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.not_an_account_2}
        </text>
        <rect
          x="500"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-expense-text, 154 72 52))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
            opacity: ".55",
          }}
        />
        <text
          x="546"
          y="46"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-expense-text, 154 72 52))",
          }}
        >
          {L.mortgage}
        </text>
        <text
          x="546"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.debt}
        </text>
        <rect
          x="598"
          y="24"
          width="92"
          height="46"
          rx="6"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-expense-text, 154 72 52))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
            opacity: ".55",
          }}
        />
        <text
          x="644"
          y="46"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-expense-text, 154 72 52))",
          }}
        >
          {L.card_debt}
        </text>
        <text
          x="644"
          y="60"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.still_to_pay}
        </text>
        <text
          x="10"
          y="102"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.three_buckets_over_the_same}
        </text>
        <rect
          x="10"
          y="112"
          width="288"
          height="30"
          rx="6"
          style={{
            fill: "rgb(var(--c-fig-balance-bg, 239 230 206))",
            stroke: "rgb(var(--c-fig-balance-line, 201 183 132))",
            strokeWidth: "1",
          }}
        />
        <text
          x="22"
          y="131"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.your_account_balances}
        </text>
        <text
          x="308"
          y="131"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.only_what_is_an_account}
        </text>
        <rect
          x="10"
          y="150"
          width="190"
          height="30"
          rx="6"
          style={{
            fill: "rgb(var(--c-fig-safe-bg, 222 230 220))",
            stroke: "rgb(var(--c-fig-safe-line, 168 184 166))",
            strokeWidth: "1",
          }}
        />
        <text
          x="22"
          y="169"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-safe, 63 86 66))",
          }}
        >
          {L.safe_to_spend}
        </text>
        <rect
          x="206"
          y="150"
          width="128"
          height="30"
          rx="6"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-safe-line, 168 184 166))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="218"
          y="169"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.already_spoken_for}
        </text>
        <text
          x="344"
          y="169"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.accounts_minus_what_is}
        </text>
        <rect
          x="10"
          y="188"
          width="680"
          height="30"
          rx="6"
          style={{
            fill: "rgb(var(--c-fig-worth-bg, 222 227 234))",
            stroke: "rgb(var(--c-fig-worth-line, 169 180 194))",
            strokeWidth: "1",
          }}
        />
        <text
          x="22"
          y="207"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-worth, 68 83 107))",
          }}
        >
          {L.net_worth}
        </text>
        <text
          x="100"
          y="207"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.everything_including_what_is}
        </text>
        <line
          x1="10"
          y1="240"
          x2="690"
          y2="240"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="10"
          y="264"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.one_flow_not_a_bucket}
        </text>
        <path
          d="M158 288h354"
          strokeDasharray="4 3"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-outflow, 142 65 48))",
            strokeWidth: "1.3",
          }}
        />
        <path
          d="M512 284l6 4-6 4"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-outflow, 142 65 48))",
            strokeWidth: "1.3",
          }}
        />
        <text
          x="10"
          y="292"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.spending_this_month}
        </text>
        <text
          x="530"
          y="292"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        >
          {L.leaves_your_household}
        </text>
        <text
          x="10"
          y="316"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.money_between_your_own}
        </text>
        <text
          x="10"
          y="340"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_widths_say_nothing_about}
        </text>
      </g>
    </svg>
  );
}
