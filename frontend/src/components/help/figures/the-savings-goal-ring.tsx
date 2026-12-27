/**
 * THE SAVINGS GOAL RING — the fill is money saved, the tick is time gone, and they are not the
 * same number. It draws the card we already ship: our own tokens are `--goal-track` and
 * `--goal-pace`, the second with "Pace is a tick, never a colour" written beside it.
 *
 * Hers, converted once from `SPEC/tekeningen/de-spaardoelring.svg`. Inline rather than an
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
  the_ring_s_fill_is_money_the:
    "The ring's fill is money, the marker is time — and they are not the same number",
  two_savings_goals_shown_as:
    "Two savings goals shown as rings. On the left, 58% of the target is saved but today's pace marker sits at 75%: the goal is behind schedule. On the right, 74% is saved and the pace marker sits at 75%: the goal is on pace. The fill shows money saved; the marker shows where the calendar says you should be today.",
  behind_pace: "BEHIND PACE",
  n58: "58%",
  saved: "saved",
  n75: "75%",
  today_s_pace: "today's pace",
  on_pace: "ON PACE",
  n74: "74%",
  saved_2: "saved",
  n75_2: "75%",
  today_s_pace_2: "today's pace",
  the_fill_is_how_much_you_ve:
    "The fill is how much you've saved. The marker is where today's date says you should be.",
  when_the_tick_sits_ahead_of:
    "When the marker sits ahead of the fill, as on the left, the goal is behind pace — not behind on saving.",
} as const;

export function TheSavingsGoalRing() {
  return (
    <svg viewBox="0 0 700 256" role="img" aria-labelledby="sdr-t sdr-d" className="h-auto w-full">
      <title id="sdr-t">{L.the_ring_s_fill_is_money_the}</title>
      <desc id="sdr-d">{L.two_savings_goals_shown_as}</desc>
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        }}
      >
        <text
          x="25"
          y="14"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.behind_pace}
        </text>
        <circle
          cx="170"
          cy="120"
          r="64"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "16",
          }}
        />
        <circle
          cx="170"
          cy="120"
          r="64"
          transform="rotate(-90 170 120)"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-balance, 107 83 17))",
            strokeWidth: "16",
            strokeDasharray: "233.2 168.9",
          }}
        />
        <line
          x1="122"
          y1="120"
          x2="86"
          y2="120"
          strokeLinecap="round"
          style={{ stroke: "rgb(var(--accent2, 168 140 92))", strokeWidth: "3" }}
        />
        <text
          x="170"
          y="117"
          textAnchor="middle"
          style={{
            fontSize: "15px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.n58}
        </text>
        <text
          x="170"
          y="133"
          textAnchor="middle"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.saved}
        </text>
        <text
          x="79"
          y="115"
          textAnchor="end"
          style={{ fontSize: "10px", fontWeight: "600", fill: "rgb(var(--accent2, 168 140 92))" }}
        >
          {L.n75}
        </text>
        <text
          x="79"
          y="129"
          textAnchor="end"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.today_s_pace}
        </text>
        <line
          x1="350"
          y1="0"
          x2="350"
          y2="190"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="375"
          y="14"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.on_pace}
        </text>
        <circle
          cx="520"
          cy="120"
          r="64"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "16",
          }}
        />
        <circle
          cx="520"
          cy="120"
          r="64"
          transform="rotate(-90 520 120)"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-fig-balance, 107 83 17))",
            strokeWidth: "16",
            strokeDasharray: "297.6 104.5",
          }}
        />
        <line
          x1="472"
          y1="120"
          x2="436"
          y2="120"
          strokeLinecap="round"
          style={{ stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "3" }}
        />
        <text
          x="520"
          y="117"
          textAnchor="middle"
          style={{
            fontSize: "15px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.n74}
        </text>
        <text
          x="520"
          y="133"
          textAnchor="middle"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.saved_2}
        </text>
        <text
          x="429"
          y="115"
          textAnchor="end"
          style={{ fontSize: "10px", fontWeight: "600", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.n75_2}
        </text>
        <text
          x="429"
          y="129"
          textAnchor="end"
          style={{ fontSize: "9px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.today_s_pace_2}
        </text>
        <line
          x1="25"
          y1="200"
          x2="675"
          y2="200"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="25"
          y="222"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.the_fill_is_how_much_you_ve}
        </text>
        <text
          x="25"
          y="242"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.when_the_tick_sits_ahead_of}
        </text>
      </g>
    </svg>
  );
}
