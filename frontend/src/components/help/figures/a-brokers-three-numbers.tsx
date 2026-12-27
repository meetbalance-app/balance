/**
 * A BROKER'S THREE NUMBERS — the cash side, the holdings and what the two make together.
 *
 * Hers, converted once from `SPEC/tekeningen/broker-drie-getallen.svg`. Inline rather than an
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
  one_brokerage_account_three:
    "One brokerage account, three numbers that answer different questions",
  a_brokerage_account_holds:
    "A brokerage account holds 800 dollars in cash and 4,000 dollars invested — what you put in — plus a gain of 350 dollars since then, from the market. Only the sum, the account value of 5,150 dollars, is what the account is worth today.",
  one_account_three_numbers: "ONE ACCOUNT, THREE NUMBERS",
  cash: "Cash",
  n800: "$800",
  invested: "Invested",
  n4_000: "$4,000",
  gain: "Gain",
  n350: "+$350",
  account_value_5_150: "Account value $5,150",
  cash_invested_gain_all: "cash + invested + gain, all together",
  cash_and_invested_are_what:
    "Cash and invested are what you put in. Gain is what the market did since.",
  only_the_total_account_value:
    "Only the total — account value — is what the account is worth right now.",
} as const;

export function ABrokersThreeNumbers() {
  return (
    <svg viewBox="0 0 700 212" role="img" aria-labelledby="brk-t brk-d" className="h-auto w-full">
      <title id="brk-t">{L.one_brokerage_account_three}</title>
      <desc id="brk-d">{L.a_brokerage_account_holds}</desc>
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
          {L.one_account_three_numbers}
        </text>
        <rect
          x="20"
          y="30"
          width="200"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="120"
          y="54"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.cash}
        </text>
        <text
          x="120"
          y="72"
          textAnchor="middle"
          style={{
            fontSize: "13px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n800}
        </text>
        <rect
          x="250"
          y="30"
          width="200"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="350"
          y="54"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.invested}
        </text>
        <text
          x="350"
          y="72"
          textAnchor="middle"
          style={{
            fontSize: "13px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n4_000}
        </text>
        <rect
          x="480"
          y="30"
          width="200"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-fig-safe-bg, 222 230 220))",
            stroke: "rgb(var(--c-fig-safe-line, 168 184 166))",
            strokeWidth: "1",
          }}
        />
        <text
          x="580"
          y="54"
          textAnchor="middle"
          style={{ fontSize: "11px", fontWeight: "600", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.gain}
        </text>
        <text
          x="580"
          y="72"
          textAnchor="middle"
          style={{ fontSize: "13px", fontWeight: "600", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.n350}
        </text>
        <rect
          x="20"
          y="100"
          width="660"
          height="34"
          rx="7"
          style={{
            fill: "rgb(var(--c-fig-worth-bg, 222 227 234))",
            stroke: "rgb(var(--c-fig-worth-line, 169 180 194))",
            strokeWidth: "1",
          }}
        />
        <text
          x="35"
          y="122"
          style={{
            fontSize: "11.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-worth, 68 83 107))",
          }}
        >
          {L.account_value_5_150}
        </text>
        <text
          x="260"
          y="122"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.cash_invested_gain_all}
        </text>
        <line
          x1="20"
          y1="150"
          x2="680"
          y2="150"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="20"
          y="172"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.cash_and_invested_are_what}
        </text>
        <text
          x="20"
          y="192"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.only_the_total_account_value}
        </text>
      </g>
    </svg>
  );
}
