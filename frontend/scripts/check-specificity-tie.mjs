#!/usr/bin/env node
/**
 * TWO STRANGERS AT THE SAME HEIGHT — the failure `check-css-shadowed.mjs` cannot see.
 *
 * That gate looks for a MODIFIER declared above the base it modifies. This is a different shape:
 * two UNRELATED selectors of equal specificity that set the same property on the same elements,
 * where nothing decides the winner but source order — so the later one wins, silently, and the
 * earlier one looks correct in every reading of it.
 *
 * It has now cost three rounds. Most recently `[data-rest="on"] .card` and `.dark .card`, both
 * (0,2,0) and 400 lines apart: the light board took the resting ground and the dark board did not
 * move at all, while its geometry changed — the half-applied state, which is worse than either
 * whole one. The rule it replaced had survived on an accident, `[data-masonry]` making it (0,3,0)
 * and putting it out of reach. It worked because it happened to weigh more, not because it was
 * right, and widening its scope removed exactly that accidental protection.
 *
 * SCOPED, BUT WIDER THAN IT WAS. It began at theme-against-state (`.dark` against `[data-rest]`),
 * which is where the first two lived. The third fell just outside it and was state-against-STATE:
 * `[data-rest="on"] .card:has([data-vorm~="onder"])` tying with `[data-rest="on"] [data-masonry]
 * .card`, both (0,3,0) — `:has()` contributes its argument's specificity, which makes a selector
 * heavier than it looks. The later rule won and a `padding-bottom: 17px` never applied for one
 * frame, while the seat measured 17 regardless because the card's 16px padding plus its 1px
 * border happen to sum to the same number. A right answer from the wrong rule is the hardest
 * kind to see, because the declaration is there and reads as if it works.
 *
 * Three of one shape is not coincidence: in this stylesheet a tie is the DEFAULT failure, not the
 * exception. So both populations are compared — theme against state, and state against state.
 * The search space is still tiny (a handful of rules on each side), so the noise stays at zero;
 * a general check over every equal-specificity pair in a 2000-line stylesheet would not.
 *
 * Run from `frontend/`:  node scripts/check-specificity-tie.mjs
 */
import { readFileSync } from "node:fs";

const CSS = "src/app/globals.css";
const src = readFileSync(CSS, "utf8");

const THEME = /(^|[\s,>+~])\.dark(?![\w-])/;
const STATE = /\[data-(rest|compact|theme)[^\]]*\]/;

/**
 * Specificity as (ids, classes+attrs+pseudo-classes, elements) — enough for this file.
 *
 * `:has()` CONTRIBUTES ITS ARGUMENT AND NOT ITSELF, per the selector spec, and getting that wrong
 * is what let this gate run green over the very bug it was written for: it scored
 * `.card:has([data-vorm~="onder"])` a class higher than the truth, so the pair never compared
 * equal and the tie was invisible. A functional pseudo-class is a heavier selector than it looks
 * and an easier one to mis-count.
 */
function specificity(sel) {
  const s = sel
    .replace(/::[\w-]+/g, " ")
    /* Unwrap `:has(x)` / `:is(x)` / `:not(x)` to just `x` — the wrapper is worth nothing on its
       own and the argument is worth exactly what it says. */
    .replace(/:(?:has|is|not|where)\(([^)]*)\)/g, (_m, inner) => " " + inner + " ")
    .trim();
  const ids = (s.match(/#[\w-]+/g) ?? []).length;
  const cls = (s.match(/\.[\w-]+|\[[^\]]+\]|:(?!:)[\w-]+/g) ?? []).length;
  const els = (s.match(/(^|[\s>+~])[a-z][\w-]*/g) ?? []).length;
  return `${ids},${cls},${els}`;
}

/**
 * SHORTHANDS EXPANDED, because a tie hides behind them.
 *
 * The third bug in this family had `padding-bottom` on one rule and `padding-block` on the other,
 * and a literal name comparison found no shared property — so the gate ran green over exactly the
 * pair it was built for. A shorthand IS the longhand it sets; comparing spellings instead of
 * effects is the same mistake as comparing selectors verbatim.
 *
 * Only the shorthands this stylesheet actually uses, and only one level: enough to be true here,
 * small enough to stay readable. A shorthand not in this map is still compared by its own name,
 * so the gate under-reports rather than inventing a tie.
 */
const SHORTHAND = {
  padding: ["padding-top", "padding-right", "padding-bottom", "padding-left"],
  "padding-block": ["padding-top", "padding-bottom"],
  "padding-inline": ["padding-right", "padding-left"],
  margin: ["margin-top", "margin-right", "margin-bottom", "margin-left"],
  "margin-block": ["margin-top", "margin-bottom"],
  "margin-inline": ["margin-right", "margin-left"],
  background: ["background-color", "background-image"],
  border: ["border-width", "border-style", "border-color"],
  "border-color": [
    "border-top-color",
    "border-right-color",
    "border-bottom-color",
    "border-left-color",
  ],
  inset: ["top", "right", "bottom", "left"],
  gap: ["row-gap", "column-gap"],
};
const expand = (prop) => [prop, ...(SHORTHAND[prop] ?? [])];

/** Every top-level rule, with the properties it sets. Comments are stripped first. */
function rules(text) {
  const clean = text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));
  const out = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(clean)) !== null) {
    const selectors = m[1]
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean);
    const props = [...m[2].matchAll(/(^|;)\s*([a-z-]+)\s*:/g)].map((p) => p[2]);
    if (!props.length) continue;
    const line = clean.slice(0, m.index).split("\n").length;
    for (const sel of selectors) {
      if (sel.startsWith("@") || sel.includes("&")) continue;
      out.push({ sel, props, line });
    }
  }
  return out;
}

/**
 * The subject is the rightmost compound — what the rule actually paints — with any functional
 * pseudo-class stripped off it.
 *
 * The second half matters and was the gate's other blind spot: `.card` and
 * `.card:has([data-vorm~="onder"])` paint the SAME elements, one of them a subset, so a tie
 * between them is a real tie. Comparing the compounds verbatim made them different subjects and
 * the pair was dropped before specificity was ever looked at.
 */
const subject = (sel) =>
  (sel.trim().split(/\s+/).pop() ?? "").replace(/:(?:has|is|not|where)\([^)]*\)/g, "");

const all = rules(src);
const themed = all.filter((r) => THEME.test(r.sel));
const stated = all.filter((r) => STATE.test(r.sel));

const findings = [];
/* Every pair worth comparing: a state rule against a theme rule, and a state rule against another
   state rule. Same-rule and mirrored pairs are dropped below by the line-order test. */
const PAIRS = [
  ...stated.flatMap((a) => themed.map((b) => [a, b])),
  ...stated.flatMap((a, i) => stated.slice(i + 1).map((b) => [a, b])),
];
for (const [a, b] of PAIRS) {
  {
    if (a.line === b.line) continue;
    if (a.sel === b.sel) continue;
    if (subject(a.sel) !== subject(b.sel)) continue;
    if (specificity(a.sel) !== specificity(b.sel)) continue;
    /* Compared as EFFECTS, not spellings: `padding-block` and `padding-bottom` are the same
       declaration seen from two sides. */
    const bEffects = new Set(b.props.flatMap(expand));
    const shared = [...new Set(a.props.flatMap(expand))].filter((p) => bEffects.has(p));
    if (!shared.length) continue;
    const loser = a.line < b.line ? a : b;
    const winner = a.line < b.line ? b : a;
    findings.push({
      loser,
      winner,
      shared: [...new Set(shared)],
      spec: specificity(a.sel),
    });
  }
}

if (findings.length === 0) {
  console.log(
    `[specificity-tie] no tie on a shared property across ${PAIRS.length} pair(s) — ` +
      `${stated.length} state rule(s) against ${themed.length} theme rule(s), and against each other.`,
  );
  process.exit(0);
}

console.error(`[specificity-tie] ${findings.length} tie(s) decided by source order alone:\n`);
for (const f of findings) {
  console.error(`  ${CSS}:${f.loser.line}  ${f.loser.sel}`);
  console.error(`  ${CSS}:${f.winner.line}  ${f.winner.sel}   <- wins, only by coming later`);
  console.error(`     both (${f.spec}), both set: ${f.shared.join(", ")}\n`);
}
console.error(
  [
    "A tie is not a decision. Give the one that should win a reason to:",
    "",
    '  html[data-rest="on"] .card      names the element the attribute is really on   (0,2,1)',
    '  [data-rest="on"] [data-x] .card  scopes it to where it applies                  (0,3,0)',
    "",
    "Moving the rule lower is not a fix — it works until someone sorts the file.",
    "",
  ].join("\n"),
);
process.exit(1);
