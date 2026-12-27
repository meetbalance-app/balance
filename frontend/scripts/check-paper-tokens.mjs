#!/usr/bin/env node
/**
 * The sheet is always paper — her `BOUWERSCHERM.md` §27, P1 and P3.
 *
 * P1: "Het vel is altijd papier." The five sheets stood on `--c-bg-surface`, so in the dark theme
 * they became anthracite with light ink while the PDF stayed light. A reader who picks a grey on a
 * dimmed sheet and prints it on a sheet that is not dimmed watches it disappear.
 *
 * P3: "Op het vel schuift de lijnfamilie één sport op." A line of 11% ink at 0.75pt leaves a laser
 * printer as a row of dots. Same tones, one step darker: `#E3DED2 → #D1CBBC`, `#EDE9DF → #E3DED2`,
 * `#D1CBBC → #C4BCAA`.
 *
 * WHY THIS IS A GATE AND NOT A REVIEW. `.report-paper` re-declares the light palette inside a dark
 * page, token by token. That list can only be right by being COMPLETE: one colour token that the
 * light `:root` defines and the sheet does not inherits the dark value and lands as a dark mark on
 * a light sheet — a single wrong swatch on the one surface that leaves the house. Nothing about
 * that is visible in a diff, and it comes back every time a token is added to the palette.
 *
 * So: every colour token in the light `:root` block must appear in `.report-paper`, with the same
 * value — except the three the sheet deliberately moves (P3) and the chrome-only ones listed below,
 * which never touch a sheet.
 *
 * Runs standalone: cd frontend && node scripts/check-paper-tokens.mjs
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = join(HERE, "..", "src", "app", "globals.css");

/** Tokens that belong to the chrome and never appear on a sheet. */
const CHROME_ONLY = new Set([
  "--c-statusbar",
  "--scrollbar-thumb",
  "--scrollbar-thumb-hover",
  "--c-bg-segment",
  // The stone is Vermogen's ground on the dashboard and nothing else's; no sheet draws it.
  "--c-stone-bg",
  "--c-stone-ink",
  "--c-stone-muted",
  "--c-stone-soft",
  "--c-stone-lift",
  "--c-stone-line",
  "--c-stone-warm",
  "--c-stone-warm-soft",
  // The Insights masthead and its mark (her v4.12) are one screen's chrome; no sheet draws them.
  "--c-masthead",
  "--c-masthead-text",
  "--c-masthead-muted",
  "--c-masthead-accent",
  "--c-insight-mark",
  "--c-insight-mark-soft",
]);

/** P3 — the three the sheet moves one step darker, and what it moves them to. */
export const PAPER_LINES = {
  "--c-border": "209 203 188",
  "--c-border-soft": "227 222 210",
  "--c-border-strong": "196 188 170",
};

/**
 * AND THE ONES THE SHEET HOLDS STILL while the screen moves under it.
 *
 * P1 is "het vel is altijd papier", and paper is #FCFAF6 — not because it borrowed the card's
 * colour but because it is its own thing, pinned by her boundary and by test A8. On 12 September
 * the owner ruled that every surface carrying the card's old colour takes the new one, so
 * `--c-bg-surface` moved to #F8F5EE on screen. The sheet did not go with it: a sheet is printed,
 * and a printed page does not follow a screen's ground. `--card-line` is here for the same reason
 * — the lines drawn ON that paper keep the weight they were drawn at.
 */
const PAPER_HOLDS = {
  "--c-bg-surface": "252 250 246",
};

/** Every `--name: value;` inside a block, in source order. */
export function declarationsIn(source, opening) {
  const start = source.indexOf(opening);
  if (start < 0) return null;
  let depth = 0;
  let i = start + opening.length - 1;
  for (; i < source.length; i++) {
    if (source[i] === "{") depth++;
    else if (source[i] === "}") {
      depth--;
      if (depth === 0) break;
    }
  }
  const body = source.slice(start + opening.length, i);
  const out = new Map();
  for (const match of body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
    out.set(match[1], match[2].trim());
  }
  return out;
}

/** A colour token is one whose value is an `r g b` triple — the form Tailwind's alpha needs. */
export function colourTokens(declarations) {
  const out = new Map();
  for (const [name, value] of declarations) {
    if (/^\d{1,3} \d{1,3} \d{1,3}$/.test(value)) out.set(name, value);
  }
  return out;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const source = readFileSync(CSS, "utf8");
  const light = colourTokens(declarationsIn(source, "  :root {"));
  const paper = declarationsIn(source, "  .report-paper,");

  if (!paper) {
    console.error("[paper-tokens] no `.report-paper` rule in globals.css");
    process.exit(1);
  }

  const missing = [];
  const wrong = [];
  for (const [name, value] of light) {
    if (CHROME_ONLY.has(name)) continue;
    const expected = PAPER_LINES[name] ?? PAPER_HOLDS[name] ?? value;
    const found = paper.get(name);
    if (found === undefined) missing.push(name);
    else if (found !== expected) wrong.push({ name, found, expected });
  }

  console.log(
    `[paper-tokens] ${light.size} colour token(s) in the light palette · ` +
      `${paper.size} on the sheet · ${Object.keys(PAPER_LINES).length} moved one step darker (P3) · ` +
      `${Object.keys(PAPER_HOLDS).length} held still while the screen moved`,
  );

  if (missing.length) {
    console.error(
      `\n[paper-tokens] ${missing.length} light token(s) the sheet does not carry — they would ` +
        `inherit the DARK value on a dark page:`,
    );
    for (const name of missing) console.error(`  ${name}`);
  }
  if (wrong.length) {
    console.error(`\n[paper-tokens] ${wrong.length} token(s) with the wrong value on the sheet:`);
    for (const w of wrong) console.error(`  ${w.name}: ${w.found}  (expected ${w.expected})`);
  }
  if (missing.length || wrong.length) process.exit(1);
  console.log("[paper-tokens] OK — the sheet is paper in both themes.");
}
