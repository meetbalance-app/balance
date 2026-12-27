/**
 * OLDEST MONEY IS SPENT FIRST — three pay days on a line, one payment out, and the day count it
 * is given.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. The Reports article crossed the 1,500-word floor of the help
 * standard (`scripts/check_help_standard.py`) with the age-of-money section in it, and that
 * section rests on one idea a reader has to see rather than be told: a payment is matched against
 * the money that arrived EARLIEST, and the days between the two are its age. The article says
 * "oldest money first" in a sentence; the sentence does not show that the payment reaches back
 * past a newer pay day to an older one.
 *
 * CHECKED BEFORE IT WAS DRAWN. `age_of_money.py` walks the inflows oldest first, takes from the
 * oldest what the payment needs (`taken = min(outflow, oldest[1])`), weights the days between the
 * two by that amount, and moves on to the next inflow only when the oldest is used up. A payment
 * smaller than the oldest inflow is therefore aged by that inflow alone, which is the case drawn.
 * The figure the article names is the average of those ages over the last ten payments; the
 * drawing says so under the line rather than drawing ten payments.
 */

/**
 * THE LABELSET, written out, as the other drawings do: `eslint.config.mjs` errors on JSX text
 * containing a letter anywhere under `src/components/**`, and an expression is not JSX text. The
 * help surface is English-only by a settled decision (`help-ui.ts`), so these are not i18n keys.
 */
const L = {
  title: "A payment is matched with the oldest money first",
  desc:
    "A timeline with three pay days of 900 dollars each: 60 days ago, 30 days ago and 2 days ago. " +
    "A payment out of 40 dollars today is matched with the oldest of them, the one 60 days ago, " +
    "even though newer money is there. Its age is 60 days. The age of money is the average of " +
    "those ages over the last ten payments.",
  heading: "OLDEST MONEY FIRST",
  payment: "Payment out today",
  amount: "−$40",
  matched: "matched with the oldest money",
  age: "its age: 60 days",
  older: "older",
  today: "today",
  d60: "60 days ago",
  d30: "30 days ago",
  d2: "2 days ago",
  pay: "$900 arrived",
  used: "this pays for it",
  waits: "not touched yet",
  average: "The figure on the line is the average of these ages over your last ten payments.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The three pay days, oldest first, on the line at `y = AXIS`. */
const PAY_DAYS = [
  { x: 90, when: L.d60, note: L.used, first: true },
  { x: 360, when: L.d30, note: L.waits, first: false },
  { x: 610, when: L.d2, note: L.waits, first: false },
] as const;

const AXIS = 150;

export function OldestMoneyIsSpentFirst() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const ink = "rgb(var(--c-text-primary, 36 30 22))";
  const accent = "rgb(var(--c-fig-balance, 107 83 17))";
  const line = "rgb(var(--c-border-strong, 209 203 188))";
  return (
    <svg viewBox="0 0 700 230" role="img" aria-labelledby="oms-t oms-d" className="h-auto w-full">
      <title id="oms-t">{L.title}</title>
      <desc id="oms-d">{L.desc}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.heading}
        </text>

        {/* TODAY'S PAYMENT, top right — the thing that needs money. */}
        <rect
          x={500}
          y={26}
          width={190}
          height={50}
          rx={10}
          style={{
            fill: "rgb(var(--c-fig-balance-bg, 239 230 206))",
            stroke: "rgb(var(--c-fig-balance-line, 201 183 132))",
          }}
        />
        <text x={516} y={46} style={{ fontSize: "11.5px", fill: accent }}>
          {L.payment}
        </text>
        <text x={516} y={67} style={{ fontSize: "17px", fontWeight: "600", fill: accent }}>
          {L.amount}
        </text>

        {/* THE REACH BACK: from the payment, over the newer pay days, down to the oldest. */}
        <path
          d={`M 600 76 C 600 112, 90 96, 90 ${AXIS - 12}`}
          style={{ fill: "none", stroke: accent, strokeWidth: 1.6, strokeDasharray: "5 4" }}
        />
        <text x={250} y={68} style={{ fontSize: "11.5px", fill: accent }}>
          {L.matched}
        </text>
        <text x={250} y={86} style={{ fontSize: "12.5px", fontWeight: "600", fill: accent }}>
          {L.age}
        </text>

        {/* THE LINE OF TIME, older on the left. */}
        <line x1={20} y1={AXIS} x2={680} y2={AXIS} style={{ stroke: line, strokeWidth: 1.5 }} />
        <text x={20} y={AXIS - 24} style={{ fontSize: "10.5px", fill: muted }}>
          {L.older}
        </text>
        <text x={680} y={AXIS + 56} textAnchor="end" style={{ fontSize: "10.5px", fill: muted }}>
          {L.today}
        </text>

        {PAY_DAYS.map((day) => (
          <g key={day.when}>
            <circle
              cx={day.x}
              cy={AXIS}
              r={9}
              style={{
                fill: day.first ? accent : "rgb(var(--c-bg-surface, 252 250 246))",
                stroke: day.first ? accent : line,
                strokeWidth: 1.5,
              }}
            />
            <text
              x={day.x}
              y={AXIS + 28}
              textAnchor="middle"
              style={{ fontSize: "12.5px", fontWeight: "600", fill: ink }}
            >
              {day.when}
            </text>
            <text
              x={day.x}
              y={AXIS + 45}
              textAnchor="middle"
              style={{ fontSize: "11.5px", fill: ink }}
            >
              {L.pay}
            </text>
            <text
              x={day.x}
              y={AXIS + 62}
              textAnchor="middle"
              style={{ fontSize: "11px", fill: day.first ? accent : muted }}
            >
              {day.note}
            </text>
          </g>
        ))}

        <text x={0} y={224} style={{ fontSize: "11px", fill: muted }}>
          {L.average}
        </text>
      </g>
    </svg>
  );
}
