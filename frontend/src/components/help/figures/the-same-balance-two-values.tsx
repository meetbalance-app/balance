/**
 * THE SAME BALANCE, TWO VALUES — a foreign-currency holding that did not move, worth a different
 * number of euros three months apart, because the rate moved instead.
 *
 * Hers, converted once from `SPEC/tekeningen/valutarisico-hetzelfde-bedrag.svg`. Inline rather
 * than an `<img>`; conversions stated in `which-balance-counts-where.tsx`.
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
  the_same_foreign_balance_two: "The same foreign balance, two different values",
  a_foreign_currency_savings:
    "A foreign-currency savings account holds the same 5,000 pounds in both snapshots. Three months ago that was worth about 6,300 dollars; today, at a different exchange rate, it is worth about 6,000 dollars — a change that happened without any deposit or withdrawal.",
  three_months_ago: "THREE MONTHS AGO",
  today: "TODAY",
  foreign_savings: "Foreign savings",
  n5_000: "£5,000",
  n4_600_at_0_92: "≈ $6,300 at $1.26/£",
  foreign_savings_2: "Foreign savings",
  n5_000_2: "£5,000",
  n4_350_at_0_87: "≈ $6,000 at $1.20/£",
  you_didn_t_touch_this:
    "You didn't touch this account. The converted value moved only because the exchange rate did.",
  balance_shows_both_numbers:
    "Balance shows both numbers, so a rate swing doesn't look like a mystery gain or loss.",
} as const;

export function TheSameBalanceTwoValues() {
  return (
    <svg viewBox="0 0 700 186" role="img" aria-labelledby="vlr-t vlr-d" className="h-auto w-full">
      <title id="vlr-t">{L.the_same_foreign_balance_two}</title>
      <desc id="vlr-d">{L.a_foreign_currency_savings}</desc>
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
          {L.three_months_ago}
        </text>
        <text
          x="376"
          y="14"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.today}
        </text>
        <rect
          x="20"
          y="30"
          width="300"
          height="78"
          rx="10"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="170"
          y="52"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.foreign_savings}
        </text>
        <text
          x="170"
          y="74"
          textAnchor="middle"
          style={{
            fontSize: "15px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n5_000}
        </text>
        <text
          x="170"
          y="94"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n4_600_at_0_92}
        </text>
        <rect
          x="380"
          y="30"
          width="300"
          height="78"
          rx="10"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="530"
          y="52"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.foreign_savings_2}
        </text>
        <text
          x="530"
          y="74"
          textAnchor="middle"
          style={{
            fontSize: "15px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.n5_000_2}
        </text>
        <text
          x="530"
          y="94"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--accent2, 168 140 92))" }}
        >
          {L.n4_350_at_0_87}
        </text>
        <line
          x1="350"
          y1="0"
          x2="350"
          y2="120"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <line
          x1="20"
          y1="124"
          x2="680"
          y2="124"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="20"
          y="146"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.you_didn_t_touch_this}
        </text>
        <text
          x="20"
          y="166"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.balance_shows_both_numbers}
        </text>
      </g>
    </svg>
  );
}
