/**
 * THE SENTENCE AND THE BAR — Settings → Filing since her answer on #1291 (21 September
 * 2026, `ANTWOORD-categorisering-overzicht-21-september.md`): two counts in serif, never a
 * percentage; one 10px track with the hairline that tells an empty bar from a broken one, filled
 * with ink to the same ratio; the micro labels at its ends; and under a soft line the waiting count
 * with the ink button beside it. Drawn from her `Balance - categorisering overzicht.dc.html`.
 * Inline rather than an `<img>`; conversions stated in `which-balance-counts-where.tsx`.
 */

/**
 * THE LABELSET, written out — her §5: the list a translator would be handed on the day the
 * English-only help decision changes (`help-ui.ts`). `title` and `desc` are the accessible name
 * and long description, referenced by `aria-labelledby`.
 */
const L = {
  two_counts_one_bar: "Two counts and one bar: what Balance sorted by itself",
  the_sentence_says_balance:
    "The sentence reads: Balance sorted 1,164 of your 1,238 transactions by itself. Under it one bar is filled to the same ratio, labeled Sorted on the left and Waiting for you on the right; under a thin line the count of 74 waiting transactions stands beside the Categorize button.",
  balance_sorted: "Balance sorted 1,164 of your 1,238 transactions by itself.",
  sorted: "SORTED",
  waiting_for_you: "WAITING FOR YOU",
  n74: "74",
  transactions_are_waiting: "transactions are waiting for you.",
  categorize: "Categorize",
} as const;

export function TheSentenceAndTheBar() {
  return (
    <svg viewBox="0 0 700 176" role="img" aria-labelledby="sab-t sab-d" className="h-auto w-full">
      <title id="sab-t">{L.two_counts_one_bar}</title>
      <desc id="sab-d">{L.the_sentence_says_balance}</desc>
      <text
        x="20"
        y="42"
        style={{
          fontFamily: "'Instrument Serif',Georgia,serif",
          /* 28, not her 30 (#1827): the English sentence is longer than her Dutch one and at 30 it
             ran to 705.7 of 700, measured in Chromium; at 28 it ends inside the track's 680. */
          fontSize: "28px",
          fill: "rgb(var(--c-text-primary, 36 30 22))",
        }}
      >
        {L.balance_sorted}
      </text>
      {/* the track: 10px, radius 999, elevated ground with the hairline inset */}
      <rect
        x="20"
        y="70"
        width="660"
        height="10"
        rx="5"
        style={{
          fill: "rgb(var(--c-bg-elevated, 240 236 226))",
          stroke: "var(--hair, rgba(36, 30, 22, 0.14))",
          strokeWidth: "1",
        }}
      />
      {/* the fill: 1,164 of 1,238 = 94 percent of the track */}
      <rect
        x="20"
        y="70"
        width="620"
        height="10"
        rx="5"
        style={{ fill: "rgb(var(--c-accent, 36 30 22))" }}
      />
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
          fontSize: "10.5px",
          fontWeight: "600",
          letterSpacing: "1.2px",
          fill: "rgb(var(--c-text-muted, 110 99 85))",
        }}
      >
        <text x="20" y="98">
          {L.sorted}
        </text>
        <text x="680" y="98" textAnchor="end">
          {L.waiting_for_you}
        </text>
      </g>
      <line
        x1="20"
        y1="116"
        x2="680"
        y2="116"
        style={{ stroke: "rgb(var(--c-border-soft, 236 232 222))", strokeWidth: "1" }}
      />
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
          fontSize: "13px",
        }}
      >
        <text x="20" y="148" style={{ fill: "rgb(var(--c-text-secondary, 74 66 56))" }}>
          <tspan style={{ fontWeight: "600", fill: "rgb(var(--c-text-primary, 36 30 22))" }}>
            {L.n74}
          </tspan>
          <tspan dx="4">{L.transactions_are_waiting}</tspan>
        </text>
        {/* the ink button, words only */}
        <rect
          x="574"
          y="130"
          width="106"
          height="30"
          rx="9"
          style={{ fill: "rgb(var(--c-accent, 36 30 22))" }}
        />
        <text
          x="627"
          y="149"
          textAnchor="middle"
          style={{ fontWeight: "500", fill: "rgb(var(--c-bg-surface, 255 255 255))" }}
        >
          {L.categorize}
        </text>
      </g>
    </svg>
  );
}
