/**
 * WHAT THE REVIEW LEAVES UNTICKED — four rows of one statement, and which of them reach the account.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *Importing a statement* is past the length where the help
 * draws (the owner's rule of 24 September 2026: above 1,500 words at least one drawing), and its
 * core is a shape rather than a sentence: one file, rows with a tick beside them, three reasons a
 * row arrives unticked, and one of those three that no click can overrule. The article says it in
 * four paragraphs; a reader choosing which rows to import reads a picture faster.
 *
 * EVERY CLAIM ON IT IS THE ARTICLE'S OWN: *Already imported* is recognised by the line itself and
 * its tick is greyed out; *Potential duplicate* and the rows inside synced history arrive unticked
 * and can be ticked back on; only ticked rows are imported; on an account with nothing synced
 * nothing is unticked.
 *
 * HER REVIEW OF 24 SEPTEMBER 2026 (B8), four corrections, all taken. No tick boxes: a tick is a
 * control, and the drawing drew the review screen instead of the money — so the rows are lines in
 * the statement, one arrow runs from the new row to the account and the other three have none, and
 * *Already imported* stands in a dashed edge because that row does not come in again (her rule 1).
 * No colour: colour is for the four figures alone (rule 4), and neither a row nor the closing
 * sentence about syncing is one of them — so everything is ink and muted ink. The amounts carry
 * `letter-spacing: 0`. And the drawing is at most 700 wide, which `help-blocks.tsx` holds for all.
 */

/**
 * HER ANSWER C1 OF 25 SEPTEMBER 2026, on her review B8: an en space (U+2002) either side of the
 * middle dot in a row. A plain space at 11.5px is as wide as the dot itself, and the row read as
 * "12 Mar·Bakery·−6,40". Spelled by its code point, because in the source an en space looks
 * exactly like the plain one it replaces. SVG text never breaks a line, so it needs no joiner to
 * stay on one.
 */
const DOT = `${String.fromCharCode(0x2002)}·${String.fromCharCode(0x2002)}`;

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It also keeps this file inside the house
 * rule that JSX text carries no letters under `src/components/**`. The help surface is
 * English-only by a settled decision (`help-ui.ts`), so these are not i18n keys.
 */
const L = {
  title: "Only checked rows are imported, and three kinds arrive unchecked",
  desc:
    "One statement with four rows. A new row arrives checked. A row already in the ledger is " +
    "marked Already imported and its checkbox is grayed out, so it cannot be imported twice. A row " +
    "that looks like one already on the account arrives unchecked as a potential duplicate, and a " +
    "row dated inside the span the bank link delivered arrives unchecked because synced history " +
    "already covers it; both can be checked again. Only checked rows reach the account. On an " +
    "account with nothing synced, nothing is unchecked, which is why syncing comes first.",
  header: "ONE STATEMENT, FOUR ROWS",
  file: "statement.csv",
  row_new: `12 Mar${DOT}Bakery${DOT}−6.40`,
  row_imported: `3 Mar${DOT}Rent${DOT}−950.00`,
  row_duplicate: `28 Feb${DOT}Supermarket${DOT}−42.10`,
  row_synced: `20 Mar${DOT}Salary${DOT}+2,450.00`,
  new_state: "New — checked",
  imported_state: "Already imported — grayed out, never twice",
  duplicate_state: "Potential duplicate — unchecked, your call",
  synced_state: "Inside synced history — unchecked, your call",
  arrow: "only checked rows",
  account: "your account",
  warn: "On an account with nothing synced, nothing is unchecked — sync first.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

type Kind = "new" | "imported" | "unticked";

const ROWS: readonly { text: string; state: string; kind: Kind }[] = [
  { text: L.row_new, state: L.new_state, kind: "new" },
  { text: L.row_imported, state: L.imported_state, kind: "imported" },
  { text: L.row_duplicate, state: L.duplicate_state, kind: "unticked" },
  { text: L.row_synced, state: L.synced_state, kind: "unticked" },
];

const FILE = { x: 0, y: 26, w: 300, rowH: 40, head: 30 } as const;

export function WhatTheReviewLeavesUnticked() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const primary = "rgb(var(--c-text-primary, 36 30 22))";
  const border = "rgb(var(--c-border-strong, 209 203 188))";
  const fileH = FILE.head + ROWS.length * FILE.rowH + 8;
  const accountY = FILE.y + FILE.head + FILE.rowH / 2 - 16;
  return (
    <svg viewBox="0 0 700 264" role="img" aria-labelledby="rev-t rev-d" className="h-auto w-full">
      <title id="rev-t">{L.title}</title>
      <desc id="rev-d">{L.desc}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.header}
        </text>

        {/* The file, its name in the head and one line per row. */}
        <rect
          x={FILE.x}
          y={FILE.y}
          width={FILE.w}
          height={fileH}
          rx={10}
          style={{ fill: "rgb(var(--c-bg-elevated, 240 236 227))", stroke: border }}
        />
        <text x={14} y={FILE.y + 20} style={{ fontSize: "11px", fontWeight: "600", fill: muted }}>
          {L.file}
        </text>

        {ROWS.map((row, i) => {
          const y = FILE.y + FILE.head + i * FILE.rowH;
          return (
            <g key={row.text}>
              <line
                x1={0}
                y1={y}
                x2={FILE.w}
                y2={y}
                style={{ stroke: "rgb(var(--c-border, 227 222 210))", strokeWidth: 1 }}
              />
              {/* The row that does not come in again stands in a dashed edge (her rule 1). */}
              {row.kind === "imported" && (
                <rect
                  x={6}
                  y={y + 5}
                  width={FILE.w - 12}
                  height={FILE.rowH - 10}
                  rx={6}
                  style={{ fill: "none", stroke: border, strokeWidth: 1.2, strokeDasharray: "4 3" }}
                />
              )}
              <text
                x={14}
                y={y + 24}
                style={{
                  fontSize: "11.5px",
                  letterSpacing: 0,
                  fill: row.kind === "new" ? primary : muted,
                  fontWeight: row.kind === "new" ? "600" : "400",
                }}
              >
                {row.text}
              </text>
              {/* The reason, beside the row it belongs to. */}
              <text
                x={FILE.w + 16}
                y={y + 24}
                style={{ fontSize: "11px", fill: row.kind === "new" ? primary : muted }}
              >
                {row.state}
              </text>
            </g>
          );
        })}

        {/* ONLY WHAT IS TICKED MOVES ON — one arrow, from the new row to the account. */}
        <rect
          x={554}
          y={accountY - 4}
          width={140}
          height={40}
          rx={10}
          style={{
            fill: "rgb(var(--c-bg-elevated, 240 236 227))",
            stroke: primary,
            strokeWidth: 1.4,
          }}
        />
        <text
          x={624}
          y={accountY + 20}
          textAnchor="middle"
          style={{ fontSize: "11.5px", fontWeight: "600", fill: primary }}
        >
          {L.account}
        </text>
        <line
          x1={444}
          y1={accountY + 16}
          x2={544}
          y2={accountY + 16}
          style={{ stroke: primary, strokeWidth: 1.6 }}
        />
        <path
          d={`M542 ${accountY + 12} L550 ${accountY + 16} L542 ${accountY + 20} Z`}
          style={{ fill: primary }}
        />
        <text
          x={494}
          y={accountY + 8}
          textAnchor="middle"
          style={{ fontSize: "10px", fill: muted }}
        >
          {L.arrow}
        </text>

        {/* The one step where order matters — a judgement, not an outflow, so ink (her rule 4). */}
        <text
          x={0}
          y={FILE.y + fileH + 24}
          style={{ fontSize: "11.5px", fontWeight: "600", fill: primary }}
        >
          {L.warn}
        </text>
      </g>
    </svg>
  );
}
