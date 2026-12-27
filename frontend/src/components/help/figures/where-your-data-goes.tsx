/**
 * WHERE YOUR DATA GOES — three places your numbers can reach, and nowhere else on its own.
 *
 * Hers, converted once from `SPEC/tekeningen/waar-je-gegevens-staan.svg`. Inline rather than an
 * `<img>` so it follows the theme; the two mechanical conversions are stated in
 * `which-balance-counts-where.tsx`.
 *
 * THE TWO SENTENCES ARE HER ANSWER A1 OF 25 SEPTEMBER 2026; the drawing is unchanged. They said
 * that nothing else leaves on its own, under a list on the same page that names exchange rates,
 * the release check and the map tiles. Now they point at that list, because the ways out belong
 * in the list and not in the figure.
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
  three_places_your_numbers: "Three places your numbers can go, and nowhere else automatically",
  your_bank_connects_to_this:
    "Your bank connects to this app, read-only, so it can calculate for you. What else leaves is in the list above, and most of it only when you switch it on.",
  three_places_and_what_moves: "THREE PLACES, AND WHAT MOVES BETWEEN THEM",
  your_bank: "Your bank",
  the_source: "the source",
  your_balances: "your balances",
  read_only: "read-only",
  this_app: "This app",
  runs_the_sums: "runs the sums",
  a_file: "a file",
  only_on_export: "only on export",
  a_file_you_export: "A file you export",
  only_if_you_ask: "only if you ask",
  nowhere_else: "Nowhere else,",
  on_its_own: "on its own",
  balance_calculates:
    "Balance calculates everything on your machine, from the numbers your bank already shows you.",
  beyond_that_list:
    "Beyond that list, nothing is copied or shared. The only other file that leaves is the one you export.",
} as const;

export function WhereYourDataGoes() {
  return (
    <svg viewBox="0 0 700 262" role="img" aria-labelledby="dta-t dta-d" className="h-auto w-full">
      <title id="dta-t">{L.three_places_your_numbers}</title>
      <desc id="dta-d">{L.your_bank_connects_to_this}</desc>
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
          {L.three_places_and_what_moves}
        </text>
        <rect
          x="20"
          y="30"
          width="140"
          height="56"
          rx="8"
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: "rgb(var(--c-border-strong, 209 203 188))",
            strokeWidth: "1",
          }}
        />
        <text
          x="90"
          y="54"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.your_bank}
        </text>
        <text
          x="90"
          y="70"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.the_source}
        </text>
        <path
          d="M160 58h120"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <path
          d="M272 54l8 4-8 4"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <text
          x="220"
          y="48"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.your_balances}
        </text>
        <text
          x="220"
          y="72"
          textAnchor="middle"
          style={{ fontSize: "10px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.read_only}
        </text>
        <rect
          x="280"
          y="30"
          width="140"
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
          {L.this_app}
        </text>
        <text
          x="350"
          y="70"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.runs_the_sums}
        </text>
        <path
          d="M420 58h120"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <path
          d="M532 54l8 4-8 4"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ fill: "none", stroke: "rgb(var(--c-fig-safe, 63 86 66))", strokeWidth: "1.3" }}
        />
        <text
          x="480"
          y="48"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.a_file}
        </text>
        <text
          x="480"
          y="72"
          textAnchor="middle"
          style={{ fontSize: "10px", fill: "rgb(var(--c-fig-safe, 63 86 66))" }}
        >
          {L.only_on_export}
        </text>
        <rect
          x="540"
          y="30"
          width="140"
          height="56"
          rx="8"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-border, 227 222 210))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <text
          x="610"
          y="54"
          textAnchor="middle"
          style={{
            fontSize: "11px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.a_file_you_export}
        </text>
        <text
          x="610"
          y="70"
          textAnchor="middle"
          style={{ fontSize: "9.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.only_if_you_ask}
        </text>
        <path
          d="M350 86v40"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-text-muted, 110 99 85))",
            strokeWidth: "1.3",
          }}
        />
        <path
          d="M346 122l4 8 4-8"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-text-muted, 110 99 85))",
            strokeWidth: "1.3",
          }}
        />
        <rect
          x="255"
          y="134"
          width="190"
          height="46"
          rx="8"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-text-muted, 110 99 85))",
            strokeWidth: "1",
            strokeDasharray: "3 2.5",
          }}
        />
        <path
          d="M271 147l20 20M291 147l-20 20"
          style={{
            fill: "none",
            stroke: "rgb(var(--c-text-muted, 110 99 85))",
            strokeWidth: "1.3",
          }}
        />
        <text
          x="302"
          y="153"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.nowhere_else}
        </text>
        <text
          x="302"
          y="169"
          style={{ fontSize: "10.5px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.on_its_own}
        </text>
        <line
          x1="20"
          y1="204"
          x2="680"
          y2="204"
          style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: "1" }}
        />
        <text
          x="20"
          y="226"
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-secondary, 87 78 66))" }}
        >
          {L.balance_calculates}
        </text>
        <text
          x="20"
          y="246"
          style={{ fontSize: "10px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.beyond_that_list}
        </text>
      </g>
    </svg>
  );
}
