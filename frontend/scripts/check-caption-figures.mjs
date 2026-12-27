#!/usr/bin/env node
/**
 * check-caption-figures — an amount set at 10.5px or smaller is SANS, never the serif.
 *
 * MEASURED, not preferred. Across the fifteen cards of `BalanceDash.dc.html` every amount at
 * 10.5px is Instrument Sans at 600 or 700 — twenty-seven of them — and not one is Newsreader.
 * At 13px and up the ratio inverts completely: twenty-nine amounts in Newsreader and none in the
 * sans. 11.5px is the one size where she genuinely mixes the two, so that size is out of scope
 * here and stays a per-element decision.
 *
 * WHY THIS IS NOT OBVIOUS FROM THE CODE. Our `.num` utility means "this is money" and carries
 * the serif with it, which is right for the answer and for a row figure and wrong for a caption:
 * at 10.5px the serif stops reading as a figure and starts reading as a different voice in the
 * sentence. Nine sites across four cards had drifted into it before this gate existed, and the
 * rule is not discoverable from `.num` itself — which is exactly why it needs enforcing rather
 * than documenting. See docs/rules/design-system.md, "Caption figures".
 *
 * WHAT IT READS. A JSX element whose className sets a type size of 10.5px or smaller, and any
 * element within the following window that carries `num` or `font-amount`. Same window
 * technique as check-amount-tabular: syntactic, one file at a time, no cascade guessing. The
 * window is deliberately small — a nested element eight lines down is usually a different block,
 * and a gate that reaches too far reports the wrong site and gets ignored.
 *
 * WHAT IT CANNOT SEE, stated so a green run is not mistaken for a proof: a caption whose size
 * comes from a shared class rather than an inline utility, and a `.num` applied through a
 * variable className. Both would need the cascade, which no static gate here has.
 *
 * WHAT IT SEES SINCE 13 SEPTEMBER: a size held in a CONST OF THE SAME FILE. `const size = dense ?
 * "text-[10.5px]" : "text-[12.5px]"` and, forty lines on, a `.num` value under it — the paper
 * ledger's dense legend — was invisible to the inline scan (status readers, #737 K6). A const
 * whose string carries a caption size is read once, and every later line that names it is a
 * caption element at that size, with a wider window because the figure is then a grandchild.
 * Her one registered exception — the dense legend's 10.5 serif, `afwijkingen.json` (13
 * September, the built state wins) — is named below with its reason.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = "src";
const CAPTION = /text-\[(\d+(?:\.\d+)?)px\]/g;

/**
 * Her three-rung table (R21, revised in round 7), and the 11.5 rung is the whole point of it.
 *
 *   9 · 10.5   ALWAYS the body face
 *   11.5       the serif ONLY with `tabular-nums` — a figure in a column that lines up.
 *              In running prose: the body face.
 *   13 and up  the serif is free
 *
 * This gate first encoded "10.5px and below is sans", read off the board, and excluded 11.5
 * because her own markup mixes the two faces there. She has now said what the mix IS, and it is
 * not untidiness: it is the difference between an amount in a COLUMN — the Begrotingen drawer
 * rows, the Veilig footer — and an amount in a SENTENCE. Aligning is exactly what the serif with
 * `tabular-nums` is for; in a sentence it is only heavier.
 *
 * So the test on that rung is `tabular-nums`, not a pixel threshold — which is also the one thing
 * a source gate can actually see, since "is this a column" is otherwise a fact about the layout.
 */
const ALWAYS_SANS = 10.5;
const SERIF_NEEDS_TABULAR = 11.5;
/* `figureFace(` IS THE SERIF ONE CALL AWAY: since block D (13 September) a paper figure asks
   `figure-face.ts` for its class list, which hands `num` to a figure and the muted ink to the
   not-measured mark. A gate that only knows the class name would have gone green on the ledger
   for the same reason K6 went green on a const — the size (here the face) moved into a name. */
const SERIF = /\b(?:num|font-amount)\b|\bfigureFace\(/;
/** Lines, not characters: a caption's figure is its own child, one or two lines down. */
const WINDOW = 10;
/** A size held in a const sits on the element's opening line; the figure is a grandchild. */
const WINDOW_VIA_CONST = 40;
/** `const name = <anything with a caption size in it>` — the size a later reference carries. */
const SIZE_CONST = /^\s*(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(.+)$/;

/**
 * Her deviations, each with the reason it stands — an entry here is a measurement in
 * `afwijkingen.json`, never a preference. The key is file + line text, so a moved line re-asks.
 */
const DEVIATIONS = [
  {
    file: "src/components/reports/builder/paper-ledger.tsx",
    text: "figureFace(",
    reason:
      "the dense legend's 10.5 serif (R21) — the designer's ruling of 13 September (afwijkingen.json A19): the built state wins",
  },
  {
    file: "src/components/reports/builder/paper-ledger.tsx",
    text: 'className={cn("tabular whitespace-nowrap text-right", figureFace(total.value))}',
    reason: "the same legend's total row, the same ruling (A19)",
  },
];

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(name)) out.push(p);
  }
  return out;
}

const findings = [];
let captions = 0;

/** The consts of one file that carry a caption size, by name → the smallest size they can be. */
function sizeConstsIn(lines) {
  const out = new Map();
  for (const line of lines) {
    const m = SIZE_CONST.exec(line);
    if (!m) continue;
    const sizes = [...m[2].matchAll(CAPTION)].map((x) => parseFloat(x[1]));
    if (sizes.length) out.set(m[1], Math.min(...sizes));
  }
  return out;
}

/**
 * The source with its comments blanked — same length, same newlines, so line numbers hold. The
 * matchers below read class names by word, and a comment that EXPLAINS `num` is not an element
 * that carries it: the ledger's F13 note ("`figureFace` hands `num` to a figure") was reported as
 * a 10.5px serif on 13 September, two lines above the call it described.
 */
function stripComments(text) {
  let out = "";
  let quote = null;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      out += c;
      if (c === "\\") {
        out += text[++i] ?? "";
        continue;
      }
      if (c === quote) quote = null;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      const end = text.indexOf("*/", i + 2);
      const stop = end === -1 ? text.length : end + 2;
      out += text.slice(i, stop).replace(/[^\n]/g, " ");
      i = stop - 1;
      continue;
    }
    if (c === "/" && text[i + 1] === "/") {
      const end = text.indexOf("\n", i);
      const stop = end === -1 ? text.length : end;
      out += " ".repeat(stop - i);
      i = stop - 1;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") quote = c;
    out += c;
  }
  return out;
}

for (const file of walk(ROOT)) {
  const lines = stripComments(readFileSync(file, "utf8")).split("\n");
  const consts = sizeConstsIn(lines);
  for (let i = 0; i < lines.length; i++) {
    /* The sizes this line sets: inline utilities, and every const of this file it names —
       skipping the const's own declaration, which is a value and not an element. */
    const sizes = [...lines[i].matchAll(CAPTION)].map((m) => ({
      size: parseFloat(m[1]),
      window: WINDOW,
    }));
    if (!SIZE_CONST.test(lines[i])) {
      for (const [name, size] of consts) {
        if (new RegExp(`(^|[^\\w$.])${name}(?![\\w$])`).test(lines[i])) {
          sizes.push({ size, window: WINDOW_VIA_CONST });
        }
      }
    }
    for (const { size, window } of sizes) {
      if (size > SERIF_NEEDS_TABULAR) continue;
      captions++;
      for (let j = i; j < Math.min(i + window, lines.length); j++) {
        // The size and the serif on the SAME element is the commonest form; a child within the
        // window is the other. Both are the same defect.
        if (!SERIF.test(lines[j])) continue;
        /* But a child that sets its OWN size is not a caption figure — it is a row figure that
           happens to live near one, and the serif is right for it. Four of this gate's first
           five findings were exactly that: a 13px amount inside a 10.5px block. A window that
           does not respect the sizes it steps over reports the wrong site, and a gate that
           reports the wrong site gets switched off. */
        const own = [...lines[j].matchAll(CAPTION)].map((x) => parseFloat(x[1]));
        if (own.length && own.every((v) => v > SERIF_NEEDS_TABULAR)) continue;
        /**
         * THE 11.5 RUNG IS NOT CHECKED, and saying so is worth more than checking it badly.
         *
         * R21 allows the serif at 11.5px only WITH `tabular-nums` — the alignment is the
         * condition, because there the serif is for a figure in a column and not in a sentence.
         * But our `.num` carries `tabular-nums`, and `.num` is what puts an amount in the serif
         * at all. So every serif amount satisfies the condition BY CONSTRUCTION: the rung cannot
         * fail, and anything it did flag would be a false positive.
         *
         * That is R1's shape one level down — a count that cannot exceed itself — and the
         * designer is the one who spotted it. Composing `.num` from `.tabular` makes the
         * dependency visible; it does not make the rung testable, because the implication is the
         * point of `.num` and not an accident of it.
         *
         * What R21 means at 11.5 is "this figure lines up in a COLUMN", and that is a fact about
         * the rendered layout — a right-aligned figure with siblings above and below at the same
         * x — not about a class list. It belongs in the design measurement, not here. Asked.
         */
        if (size > ALWAYS_SANS) continue;
        const rel = relative(".", file);
        if (DEVIATIONS.some((d) => d.file === rel && lines[j].trim() === d.text)) continue;
        // One site, once: a const's own line and the element that names it can reach the same figure.
        if (findings.some((f) => f.file === rel && f.line === j + 1)) break;
        findings.push({
          file: relative(".", file),
          line: j + 1,
          size,
          text: lines[j].trim().slice(0, 96),
        });
        break;
      }
    }
  }
}

if (findings.length) {
  console.error(`[caption-figures] ${findings.length} figure(s) breaking R21's letter table:`);
  for (const f of findings)
    console.error(`  - ${f.file}:${f.line}  (${f.size}px)\n      ${f.text}`);
  console.error(
    "\nFix: drop `num` and keep `tabular` — the digit-width guarantee is what `num` was " +
      "carrying\nthat is still wanted here; the serif is what it was carrying that is not. Her " +
      "own board sets\nevery 10.5px amount in Instrument at 600/700 and none in Newsreader.\n" +
      "If a case is genuinely an exception, it belongs in design-system.md with its measurement,\n" +
      "not in a className.",
  );
  process.exit(1);
}

console.log(
  `[caption-figures] ${captions} caption-size element(s); none sets an amount in the serif`,
);
console.log(
  "  R21's table: 9 and 10.5 are ALWAYS the body face — measured on her board, 27 amounts at\n" +
    "  10.5px and all 27 sans. That is the rung this gate checks, and the only one it can.\n" +
    "  THE 11.5 RUNG IS NOT CHECKED: it allows the serif only WITH tabular-nums, and our .num\n" +
    "  carries tabular-nums — so every serif amount passes by construction and the rung cannot\n" +
    "  fail. What it means there is 'lines up in a COLUMN', which is a fact about the rendered\n" +
    "  layout and not about a class list.",
);
