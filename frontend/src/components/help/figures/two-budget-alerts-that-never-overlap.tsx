/**
 * TWO BUDGET ALERTS THAT NEVER OVERLAP — where each one fires, on the axis they share.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. The thresholds table gives *Budget* and *Budget pace* a row
 * each, and the thing a reader has to hold in their head is the clause at the end of the second:
 * *"what the category has spent plus the payments still planned this month would land at 110% of
 * the budget or more — and only while actual spend is still under 90%, so the two never fire
 * together."* Two rules with an exclusion between them is exactly what one axis shows and two
 * table rows cannot.
 *
 * ONE AXIS, WHICH IS THE POINT. Both alerts are read off the same number — what this category has
 * spent as a share of its month's budget — so they belong on one line, and the handover at 90% is
 * then a place rather than a sentence. Below 90 the pace alert is allowed to speak about where the
 * month is HEADING; at 90 the actual figure takes over and the pace alert goes quiet.
 *
 * NEITHER NUMBER HAS A FIELD, and the drawing says so: the article's table marks both "fixed". A
 * reader who goes looking for a slider should learn here that there is not one.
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
  the_two_budget_alerts: "The two budget alerts hand over at 90%, and never speak at once",
  below_ninety_percent:
    "Below 90 percent of a category's monthly budget, the pace alert fires if what is spent plus " +
    "what is still planned this month would land at 110 percent or more. At 90 percent the " +
    "pace alert goes quiet and the budget alert warns; at 100 percent it turns critical. " +
    "Neither threshold has a field in the app.",
  share_of_the_month: "SHARE OF THIS CATEGORY'S MONTHLY BUDGET",
  zero: "0%",
  ninety: "90%",
  hundred: "100%",
  budget_pace: "Budget pace",
  pace_rule: "if spent plus what is still planned would land at 110% or more",
  pace_quiet: ["silent from 90% —", "the actual figure has taken over"],
  budget_warning: "Budget · warning",
  budget_critical: "Budget · critical",
  neither_has_a_field: "Neither number has a field in the app. Both are fixed.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The axis: 0% at x=0 and 110% at x=620, so 90 and 100 land where they belong. */
const AXIS_W = 620;
const AXIS_Y = 96;
const at = (pct: number) => (pct / 110) * AXIS_W;

export function TwoBudgetAlertsThatNeverOverlap() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const safe = "rgb(var(--c-fig-safe, 63 86 66))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  const balance = "rgb(var(--c-fig-balance, 107 83 17))";
  return (
    <svg viewBox="0 0 700 208" role="img" aria-labelledby="alr-t alr-d" className="h-auto w-full">
      <title id="alr-t">{L.the_two_budget_alerts}</title>
      <desc id="alr-d">{L.below_ninety_percent}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.share_of_the_month}
        </text>

        {/* WHERE THE PACE ALERT MAY SPEAK — everything under 90%, drawn as a band rather than a
            point, because it is a condition on a range and not a threshold. */}
        <rect
          x={0}
          y={AXIS_Y - 34}
          width={at(90)}
          height={28}
          rx={6}
          style={{
            fill: "rgb(var(--c-fig-balance-bg, 239 230 206))",
            stroke: "rgb(var(--c-fig-balance-line, 201 183 132))",
          }}
        />
        <text x={12} y={AXIS_Y - 15} style={{ fontSize: "12px", fontWeight: "600", fill: balance }}>
          {L.budget_pace}
        </text>
        <text x={110} y={AXIS_Y - 15} style={{ fontSize: "11px", fill: balance }}>
          {L.pace_rule}
        </text>

        {/* And where it does not: from 90 on, nothing is drawn for it but the reason is said. */}
        {/* On two lines (#1827): on one it ran to 759 of 700, measured in Chromium. */}
        <text x={at(90) + 12} y={AXIS_Y - 21} style={{ fontSize: "10.5px", fill: muted }}>
          {L.pace_quiet.map((line, n) => (
            <tspan key={line} x={at(90) + 12} dy={n === 0 ? 0 : 12}>
              {line}
            </tspan>
          ))}
        </text>

        {/* THE AXIS. */}
        <line
          x1={0}
          y1={AXIS_Y}
          x2={AXIS_W}
          y2={AXIS_Y}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))", strokeWidth: 1.5 }}
        />
        {[
          { pct: 0, label: L.zero },
          { pct: 90, label: L.ninety },
          { pct: 100, label: L.hundred },
        ].map((tick) => (
          <g key={tick.label}>
            <line
              x1={at(tick.pct)}
              y1={AXIS_Y - 5}
              x2={at(tick.pct)}
              y2={AXIS_Y + 5}
              style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
            />
            <text
              x={at(tick.pct)}
              y={AXIS_Y + 20}
              /* The 0% tick sits on the frame's left edge: centred, its label began at −8 (#1827). */
              textAnchor={tick.pct === 0 ? "start" : "middle"}
              style={{ fontSize: "11px", fill: muted }}
            >
              {tick.label}
            </text>
          </g>
        ))}

        {/* THE TWO POINTS WHERE THE BUDGET ALERT ITSELF FIRES. */}
        <circle cx={at(90)} cy={AXIS_Y} r={5} style={{ fill: safe }} />
        <text
          x={at(90) - 6}
          y={AXIS_Y + 44}
          textAnchor="end"
          style={{ fontSize: "12px", fill: safe }}
        >
          {L.budget_warning}
        </text>
        <circle cx={at(100)} cy={AXIS_Y} r={5} style={{ fill: outflow }} />
        <text x={at(100) + 10} y={AXIS_Y + 44} style={{ fontSize: "12px", fill: outflow }}>
          {L.budget_critical}
        </text>

        <text x={0} y={AXIS_Y + 82} style={{ fontSize: "11px", fill: muted }}>
          {L.neither_has_a_field}
        </text>
      </g>
    </svg>
  );
}
