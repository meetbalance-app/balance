#!/usr/bin/env node
/**
 * A LIT TILE HAS A REASON, AND THE READER CAN SEE IT — her ruling of 11 August, as a gate.
 *
 * R16 gives a card one signal, carried by the icon tile, and the reason for it is not optional
 * decoration: colour never carries this alone. Her rule in full — a card with a signal has a
 * reason, the reason is a clause of the reading line, and that clause is never shed. Clauses are
 * dropped from the BACK, so a reason at the back is the first thing a narrow column throws away;
 * then the tile is a colour explaining nothing, and whether it explains anything depends on how
 * wide the column happens to be.
 *
 * HALF OF IT IS CONSTRUCTION, AND THAT HALF IS NOT THIS FILE. `CardAnswer` takes the signal and
 * prepends `signal.reason` itself, and `fitReadingLine` assigns `parts[0]` without measuring it —
 * so ORDER is a property of the renderer rather than a habit of whoever typed the array. That is
 * settled and nothing can undo it from a call site.
 *
 * WHAT IS LEFT IS PRESENCE, and no type can carry it. The head and the answer are two sibling
 * components — `CardHeader` is an ancestor of `CardAnswer` in none of the six cards that render
 * both, and it has no `children` — so neither can check the other, and a card can light the tile
 * on one and stay silent on the other. That is exactly the defect one level up from the one the
 * single `signal` object closed: a colour with no referent, moved from inside the head to between
 * the head and the answer.
 *
 * So this reads the source: a file that passes a signal to a head must pass THE SAME EXPRESSION
 * to its answer. Same expression, not merely some signal — two independently computed signals on
 * one card is how the tint and the sentence came to hang on different conditions in Begrotingen
 * (`overCount > 0` for the colour, `worstOver` for the words), so the colour could arrive without
 * them.
 *
 * NOT CHECKED HERE, deliberately: whether the reason is a good sentence. That is hers.
 *
 * Run from `frontend/`:  node scripts/check-signal-reason-first.mjs
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const ROOT = "src";

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(p);
  }
  return out;
}

/** Blank comments rather than delete them, so every line number after one still points home. */
function decomment(src) {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/^(\s*)\/\/.*$/gm, "$1");
}

/**
 * The `signal={…}` expression starting at `from`, brace-counted.
 *
 * Counted rather than matched: every real signal in this tree is a ternary around an object
 * literal spanning several lines, and a regex that stops at the first `}` returns half of one.
 */
function expressionAt(src, from) {
  const open = src.indexOf("{", from);
  if (open === -1) return null;
  let depth = 0;
  for (let i = open; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") {
      depth--;
      if (depth === 0) return src.slice(open + 1, i);
    }
  }
  return null;
}

/** Whitespace-insensitive, so reformatting one of the two sites is not a finding. */
const norm = (s) => s.replace(/\s+/g, " ").trim();

/** Index just past the `>` that closes the opening tag beginning at `open`.
 *
 *  Brace- and string-aware, because a JSX prop routinely contains both: `value={<X a=">" />}`
 *  ends the OUTER tag nowhere near its first `>`. Returns the source length when the tag is
 *  unterminated, which makes an unparseable file fail loudly rather than silently reattribute. */
function tagEnd(src, open) {
  let depth = 0;
  let quote = null;
  for (let i = open + 1; i < src.length; i++) {
    const c = src[i];
    if (quote) {
      if (c === quote && src[i - 1] !== "\\") quote = null;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") quote = c;
    else if (c === "{") depth++;
    else if (c === "}") depth--;
    else if (c === ">" && depth === 0) return i + 1;
  }
  return src.length;
}

const findings = [];
let paired = 0;

/* The file that DEFINES the components hands the signal from `CardHeader` down to `CardTile`, and
   that is the plumbing this gate exists to rely on rather than a card to judge. */
const DEFINITION = join("src", "components", "ui", "card-header.tsx");

for (const file of walk(ROOT)) {
  if (file === DEFINITION) continue;
  const raw = readFileSync(file, "utf8");
  if (!raw.includes("signal=")) continue;
  const src = decomment(raw);
  const lines = src.split("\n");

  // Where the signal is passed, and to what.
  const sites = [];
  for (let i = 0; i < lines.length; i++) {
    const at = lines[i].indexOf("signal=");
    if (at === -1) continue;
    const abs = lines.slice(0, i).join("\n").length + 1 + at;
    const expr = expressionAt(src, abs);
    if (expr !== null) sites.push({ line: i + 1, abs, expr: norm(expr) });
  }
  if (sites.length === 0) continue;

  /* Which component each site belongs to: the nearest `<Name` whose OPENING TAG IS STILL OPEN at
     the prop. "The nearest `<Name` above it" was the first version and it misreads a component
     nested inside an earlier prop — `<CardAnswer value={<ExplainableAmount … />} signal={signal}>`
     attributed the signal to ExplainableAmount and reported a card that hands its signal over
     correctly. The tag's own end is found by scanning forward from `<Name` for the first `>` that
     is not inside a brace expression or a string; if that end lies past the prop, the prop is
     inside this tag. */
  const owners = sites.map((s) => {
    let owner = "?";
    for (let i = s.abs - 1; i >= 0; i--) {
      if (src[i] !== "<") continue;
      const m = /^<([A-Z][A-Za-z0-9_]*)\b/.exec(src.slice(i, i + 60));
      if (!m) continue;
      if (tagEnd(src, i) > s.abs) {
        owner = m[1];
        break;
      }
    }
    return { ...s, owner };
  });

  const heads = owners.filter((o) => o.owner !== "CardAnswer");
  const answers = owners.filter((o) => o.owner === "CardAnswer");
  const hasAnswer = /<CardAnswer\b/.test(src);

  for (const head of heads) {
    // A card with no reading line at all cannot lead one; that is its own finding.
    if (!hasAnswer) {
      findings.push({ file, line: head.line, kind: "no-answer", owner: head.owner });
      continue;
    }
    const twin = answers.find((a) => a.expr === head.expr);
    if (!twin) {
      findings.push({
        file,
        line: head.line,
        kind: answers.length ? "different-expression" : "answer-has-none",
        owner: head.owner,
        expr: head.expr.slice(0, 90),
      });
      continue;
    }
    paired++;
  }
}

if (findings.length === 0) {
  console.log(
    `[signal-reason] ${paired} lit tile(s), each one's reason leading its card's reading line.`,
  );
  process.exit(0);
}

console.error(`[signal-reason] ${findings.length} signal(s) a reader cannot account for:\n`);
for (const f of findings) {
  console.error(`  - ${f.file}:${f.line}  (${f.owner})`);
  if (f.kind === "no-answer")
    console.error(`      the card lights a tile and renders no reading line at all`);
  if (f.kind === "answer-has-none")
    console.error(`      CardAnswer does not receive the signal, so the reason is spoken only to`);
  if (f.kind === "answer-has-none") console.error(`      a screen reader`);
  if (f.kind === "different-expression")
    console.error(`      CardAnswer receives a DIFFERENT signal expression than the head does`);
  if (f.expr) console.error(`      head: ${f.expr}`);
}
console.error(`
Fix: pass the SAME signal to both.

    const signal = worstOver ? { kind: "over", reason: t("…") } : undefined;
    <CardHeader … signal={signal} />
    <CardAnswer … signal={signal} note={[…]} />

\`CardAnswer\` puts the reason at the front of the reading line itself and \`fitReadingLine\` never
measures the first clause, so the reason survives every column width. It cannot do that for a card
that does not hand it over — and the head and the answer are siblings, so neither can find out from
the other. Hence a gate rather than a type.

One expression, not two: a tint computed from one condition and a sentence from another is how a
colour arrives without its words.`);
process.exit(1);
