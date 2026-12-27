/**
 * A VALUE THAT STOOD STILL — a mortgage entered at $240,000 three years ago and never touched: the
 * entry stays flat while what is really owed steps down with every monthly payment, and the gap
 * between them is debt the net worth still counts.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING, and why it is this one. The page's central warning is a
 * failure that does not look like one, and prose can only say that; a flat line beside a falling
 * one shows it. The steps are the 36 monthly payments, the shaded wedge is the error, and the one
 * mark the app gives is drawn in its own words — `ageLabel()` in `settings/sections/assets.tsx`
 * says "Behind · 3 years" for a value 36 months old.
 *
 * NO INVENTED PRECISION. The only amount is the one the page itself names. How far the real debt
 * fell is left unnumbered, because it depends on a rate and a term the page never gives, and the
 * drawing says it is not to scale rather than let the drop be read as a size.
 */

/**
 * THE LABELSET, written out — her §5: the list a translator would be handed on the day the
 * English-only help decision changes (`help-ui.ts`). `title` and `desc` are the accessible name
 * and long description, referenced by `aria-labelledby`.
 */
const L = {
  title: "A mortgage entry that stood still for three years",
  desc: "A mortgage entered at $240,000 three years ago and never updated. The entry stays flat at $240,000, while what is really owed goes down a little with every monthly payment. The widening gap between the two lines is debt already paid off that your net worth still counts, so your net worth comes out too low. The entry's Value history on Assets & liabilities says Behind · 3 years; your net worth itself carries no mark. Not drawn to scale.",
  heading: "ONE MORTGAGE ENTRY, THREE YEARS ON",
  amount: "$240,000",
  entry_says: "what the entry says",
  behind: "Behind · 3 years",
  behind_where: "in the entry's Value history;",
  no_mark: "your net worth carries no mark",
  owed: "What you really owe",
  owed_how: "down with every payment",
  gap: "What your net worth gets wrong",
  gap_how: "paid off, but still counted as debt",
  entered: "entered, three years ago",
  today: "today",
  line1:
    "Nothing updates the entry, and no message reaches you. Your net worth comes out too low, and looks right.",
  line2:
    "Not to scale. What you really owe is on your mortgage statement: update the entry when it arrives.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";
const INK = "rgb(var(--c-text-primary, 36 30 22))";
const SECONDARY = "rgb(var(--c-text-secondary, 87 78 66))";
const MUTED = "rgb(var(--c-text-muted, 110 99 85))";

/** The plot: three years of monthly payments, one step each. */
const X0 = 20;
const MONTHS = 36;
const STEP_W = 13;
const STEP_H = 3;
const X1 = X0 + MONTHS * STEP_W;
const ENTRY_Y = 62;
const OWED_Y = ENTRY_Y + MONTHS * STEP_H;
const AXIS_Y = 186;
const YEAR_W = 12 * STEP_W;

/** What is owed, from the day of entry: each month flat, then the payment takes a step off. */
const STAIRS = `M${X0} ${ENTRY_Y}` + `h${STEP_W}v${STEP_H}`.repeat(MONTHS);
/** The gap: along the entry, down to today's debt, and back up the steps. */
const GAP = `M${X0} ${ENTRY_Y}H${X1}V${OWED_Y}` + `v-${STEP_H}h-${STEP_W}`.repeat(MONTHS) + "Z";

const COLUMN = X1 + 16;

export function AValueThatStoodStill() {
  return (
    <svg viewBox="0 0 700 270" role="img" aria-labelledby="vss-t vss-d" className="h-auto w-full">
      <title id="vss-t">{L.title}</title>
      <desc id="vss-d">{L.desc}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={X0}
          y="16"
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: "1.4px", fill: MUTED }}
        >
          {L.heading}
        </text>

        {/* CLAY, the tone of a debt in the bar, at low opacity (her correction of 5 October 2026):
          the gap is debt standing too high, and blue appears nowhere else in Balance. The
          attribute is the light theme's and the static drawing's; the dark theme's rule wins. */}
        <path
          d={GAP}
          fillOpacity="0.14"
          className="dark:[fill-opacity:0.22]"
          style={{ fill: "rgb(var(--c-expense, 165 77 62))" }}
        />
        <path d={STAIRS} style={{ fill: "none", stroke: SECONDARY, strokeWidth: "1.5" }} />
        <line x1={X0} y1={ENTRY_Y} x2={X1} y2={ENTRY_Y} style={{ stroke: INK, strokeWidth: "2" }} />
        <circle cx={X0} cy={ENTRY_Y} r="3.5" style={{ fill: INK }} />

        <text
          x={X1 - 12}
          y="98"
          textAnchor="end"
          style={{ fontSize: "11.5px", fontWeight: "600", fill: INK }}
        >
          {L.gap}
        </text>
        <text x={X1 - 12} y="114" textAnchor="end" style={{ fontSize: "11px", fill: SECONDARY }}>
          {L.gap_how}
        </text>

        {/* Three years, one tick each: the drawing's only scale is time. */}
        <line
          x1={X0}
          y1={AXIS_Y}
          x2={X1}
          y2={AXIS_Y}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))", strokeWidth: "1" }}
        />
        {[0, 1, 2, 3].map((year) => (
          <line
            key={year}
            x1={X0 + year * YEAR_W}
            y1={AXIS_Y}
            x2={X0 + year * YEAR_W}
            y2={AXIS_Y + 4}
            style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))", strokeWidth: "1" }}
          />
        ))}
        <text x={X0} y="203" style={{ fontSize: "10.5px", fill: MUTED }}>
          {L.entered}
        </text>
        <text x={X1} y="203" textAnchor="end" style={{ fontSize: "10.5px", fill: MUTED }}>
          {L.today}
        </text>

        <text x={COLUMN} y="67" style={{ fontSize: "15px", fontWeight: "600", fill: INK }}>
          {L.amount}
        </text>
        <text x={COLUMN} y="83" style={{ fontSize: "11px", fill: SECONDARY }}>
          {L.entry_says}
        </text>
        <rect
          x={COLUMN}
          y="96"
          width="100"
          height="20"
          rx="10"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x={COLUMN + 50}
          y="110"
          textAnchor="middle"
          style={{ fontSize: "10.5px", fontWeight: "600", fill: INK }}
        >
          {L.behind}
        </text>
        <text x={COLUMN} y="132" style={{ fontSize: "10.5px", fill: MUTED }}>
          {L.behind_where}
        </text>
        <text x={COLUMN} y="146" style={{ fontSize: "10.5px", fill: MUTED }}>
          {L.no_mark}
        </text>

        <text x={COLUMN} y="174" style={{ fontSize: "11.5px", fontWeight: "600", fill: SECONDARY }}>
          {L.owed}
        </text>
        <text x={COLUMN} y="189" style={{ fontSize: "11px", fill: MUTED }}>
          {L.owed_how}
        </text>

        <line
          x1={X0}
          y1="220"
          x2="680"
          y2="220"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text x={X0} y="241" style={{ fontSize: "11.5px", fill: SECONDARY }}>
          {L.line1}
        </text>
        <text x={X0} y="259" style={{ fontSize: "10.5px", fill: MUTED }}>
          {L.line2}
        </text>
      </g>
    </svg>
  );
}
