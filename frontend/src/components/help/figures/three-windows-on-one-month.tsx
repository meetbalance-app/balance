/**
 * THREE WINDOWS ON ONE MONTH — budget states the whole month at once, upcoming looks only forward
 * from today, and the forecast is the only one that adds the month up as a running total.
 *
 * Hers, converted once from `SPEC/tekeningen/drie-blikken-op-dezelfde-maand.svg`. Inline rather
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
  three_windows_on_the_same_30: "Three windows on the same 30 days",
  budget_states_one_figure_for:
    "Budget states one figure for the whole month at once. Upcoming only looks forward from today, marking specific bills still to come. Forecast is the only one that adds up the whole month as a running total, actual so far and projected for the rest.",
  three_windows_on_the_same_30_2: "THREE WINDOWS ON THE SAME 30 DAYS",
  today: "today",
  budget: "Budget",
  one_figure_for_the_whole: "one figure for the whole month",
  upcoming: "Upcoming",
  rent: "rent",
  phone: "phone",
  insurance: "insurance",
  only_what_is_already: "only what is already scheduled, from today onward",
  forecast: "Forecast",
  solid_actual_so_far_middot:
    "solid: actual so far &middot; faded: projected for the rest of the month",
  budget_sets_one_number_for:
    "Budget sets one number for the whole month. Upcoming only looks forward, at what is already scheduled.",
  forecast_is_the_only_one:
    "Forecast is the only one that adds up the whole month — what already happened, plus where the rest is heading.",
} as const;

export function ThreeWindowsOnOneMonth() {
  return (
    <svg viewBox="0 0 700 268" role="img" aria-labelledby="drb-t drb-d" className="h-auto w-full">
      <title id="drb-t">{L.three_windows_on_the_same_30}</title>
      <desc id="drb-d">{L.budget_states_one_figure_for}</desc>
      <g
        style={{
          fontFamily: "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
        }}
      >
        <text
          x="10"
          y="14"
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: "1.4px",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.three_windows_on_the_same_30_2}
        </text>
        <line
          x1="416"
          y1="32"
          x2="416"
          y2="204"
          style={{
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <circle cx="416" cy="32" r="3" style={{ fill: "rgb(var(--c-text-muted, 110 99 85))" }} />
        <text
          x="416"
          y="26"
          textAnchor="middle"
          style={{
            fontSize: "10px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.today}
        </text>
        <text
          x="10"
          y="60"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.budget}
        </text>
        <path
          d="M70 56v16M70 64h590M660 56v16"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-text-secondary, 87 78 66))",
            strokeWidth: "1.3",
          }}
        />
        <text
          x="365"
          y="82"
          textAnchor="middle"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.one_figure_for_the_whole}
        </text>
        <text
          x="10"
          y="120"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.upcoming}
        </text>
        <line
          x1="70"
          y1="124"
          x2="660"
          y2="124"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <line
          x1="456"
          y1="116"
          x2="456"
          y2="132"
          style={{ stroke: "rgb(var(--c-fig-outflow, 142 65 48))", strokeWidth: "1.3" }}
        />
        <text
          x="456"
          y="108"
          textAnchor="middle"
          style={{ fontSize: "8.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.rent}
        </text>
        <line
          x1="538"
          y1="116"
          x2="538"
          y2="132"
          style={{ stroke: "rgb(var(--c-fig-outflow, 142 65 48))", strokeWidth: "1.3" }}
        />
        <text
          x="538"
          y="108"
          textAnchor="middle"
          style={{ fontSize: "8.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.phone}
        </text>
        <line
          x1="619"
          y1="116"
          x2="619"
          y2="132"
          style={{ stroke: "rgb(var(--c-fig-outflow, 142 65 48))", strokeWidth: "1.3" }}
        />
        <text
          x="619"
          y="108"
          textAnchor="middle"
          style={{ fontSize: "8.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.insurance}
        </text>
        <text
          x="10"
          y="142"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.only_what_is_already}
        </text>
        <text
          x="10"
          y="178"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.forecast}
        </text>
        <rect
          x="70"
          y="172"
          width="346"
          height="14"
          style={{ fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        />
        <rect
          x="416"
          y="172"
          width="244"
          height="14"
          style={{ fill: "rgb(var(--c-fig-outflow, 142 65 48))", opacity: ".32" }}
        />
        <text
          x="10"
          y="200"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.solid_actual_so_far_middot}
        </text>
        <line
          x1="10"
          y1="214"
          x2="690"
          y2="214"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="10"
          y="236"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.budget_sets_one_number_for}
        </text>
        <text
          x="10"
          y="256"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.forecast_is_the_only_one}
        </text>
      </g>
    </svg>
  );
}
