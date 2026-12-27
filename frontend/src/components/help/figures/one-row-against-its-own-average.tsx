/**
 * ONE ROW AGAINST ITS OWN AVERAGE — the colour rule of the table "Where your money goes" (her answer
 * to #1662, §4.4, and her answer of 28 September 2026, §1a): each full year against the mean of its
 * own row over the full years in view, within 3% plain, one step up to 12% and a second past it,
 * ochre above and ink below; the half first year and the running year muted and never coloured.
 * Drawn from her `Balance - Insights v2`: the cell (30 high, radius 5), the four steps at her alphas,
 * the head's second line. Reviewed by her on 28 September 2026 and kept, with four corrections: the
 * name in the table's serif, the head's second line at 10.5, the sentences at 11.5, and the third
 * sentence saying "never coloured". Inline rather than an `<img>`; conversions stated in
 * `which-balance-counts-where.tsx`.
 */

/**
 * THE LABELSET, written out — her §5: the list a translator would be handed on the day the
 * English-only help decision changes (`help-ui.ts`). `title` and `desc` are the accessible name
 * and long description, referenced by `aria-labelledby`.
 */
const L = {
  title: "One row of the table, set against its own average",
  desc: "One category over seven years. The five full years are compared with their own average of 4,784: 2021 and 2024 lie below it and are shaded ink, 2023 lies more than 12% above and is shaded ochre twice, 2025 a little above and ochre once, 2022 within 3% and plain. 2020 began in June and 2026 is still running: both are muted and never colored.",
  heading: "ONE ROW, SET AGAINST ITSELF",
  name: "Groceries",
  from_jun: "from Jun",
  up_to_sep: "up to Sep",
  average: "average of the full years: 4,784",
  line1: "Each year is set against the average of its own row over the full years in view.",
  line2:
    "Within 3% it stays plain; beyond that one step, and a second past 12% — ochre above, ink below.",
  line3:
    "A part of a year — the first, when your ledger began mid-year, and the running one — is muted and never colored.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";
/** The table's serif, with the app's own fallback (her correction of 28 September). */
const SERIF = "var(--font-newsreader),Newsreader,Georgia,serif";
const INK = "rgb(var(--c-text-primary, 36 30 22))";
const MUTED = "rgb(var(--c-text-muted, 110 99 85))";

/** Her four steps (§4.4): ochre at 20% and 42% above, ink at 6% and 14% below. */
const GROUND: Record<number, string> = {
  2: "rgb(var(--c-insight-mark-soft, 184 146 58) / 0.42)",
  1: "rgb(var(--c-insight-mark-soft, 184 146 58) / 0.2)",
  [-1]: "rgb(var(--c-text-primary, 36 30 22) / 0.06)",
  [-2]: "rgb(var(--c-text-primary, 36 30 22) / 0.14)",
};

/** The row: the year, its figure, its step (null: not compared), and the head's second line. */
const CELLS: { year: string; value: string; step: number | null; note?: string }[] = [
  { year: "2020", value: "2,350", step: null, note: L.from_jun },
  { year: "2021", value: "4,500", step: -1 },
  { year: "2022", value: "4,650", step: 0 },
  { year: "2023", value: "5,400", step: 2 },
  { year: "2024", value: "4,420", step: -1 },
  { year: "2025", value: "4,950", step: 1 },
  { year: "2026", value: "3,040", step: null, note: L.up_to_sep },
];

const X0 = 140;
const PITCH = 78;
const W = 72;

export function OneRowAgainstItsOwnAverage() {
  return (
    <svg viewBox="0 0 700 226" role="img" aria-labelledby="ora-t ora-d" className="h-auto w-full">
      <title id="ora-t">{L.title}</title>
      <desc id="ora-d">{L.desc}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x="20"
          y="16"
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: "1.4px", fill: MUTED }}
        >
          {L.heading}
        </text>
        {CELLS.map((cell, i) => {
          const x = X0 + i * PITCH;
          const muted = cell.step === null;
          return (
            <g key={cell.year}>
              <text
                x={x + W - 8}
                y="44"
                textAnchor="end"
                style={{ fontSize: "11.5px", fill: MUTED }}
              >
                {cell.year}
              </text>
              {cell.note ? (
                <text
                  x={x + W - 8}
                  y="57"
                  textAnchor="end"
                  style={{ fontSize: "10.5px", fill: MUTED }}
                >
                  {cell.note}
                </text>
              ) : null}
              <rect
                x={x}
                y="68"
                width={W}
                height="30"
                rx="5"
                style={{ fill: cell.step ? GROUND[cell.step] : "none" }}
              />
              <text
                x={x + W - 8}
                y="88"
                textAnchor="end"
                style={{ fontSize: "13px", fill: muted ? MUTED : INK }}
              >
                {cell.value}
              </text>
            </g>
          );
        })}
        <text x="20" y="89" style={{ fontFamily: SERIF, fontSize: "17px", fill: INK }}>
          {L.name}
        </text>
        {/* The bracket under the five full years: the base the colour is taken against. */}
        <path
          d={`M${X0 + PITCH} 108v6H${X0 + 5 * PITCH + W}v-6`}
          style={{ fill: "none", stroke: MUTED, strokeWidth: "1" }}
        />
        <text
          x={(X0 + PITCH + X0 + 5 * PITCH + W) / 2}
          y="130"
          textAnchor="middle"
          style={{ fontSize: "11.5px", fill: MUTED }}
        >
          {L.average}
        </text>
        <g style={{ fontSize: "11.5px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}>
          <text x="20" y="164">
            {L.line1}
          </text>
          <text x="20" y="184">
            {L.line2}
          </text>
          <text x="20" y="204">
            {L.line3}
          </text>
        </g>
      </g>
    </svg>
  );
}
