#!/usr/bin/env node
/**
 * check-css-shadowed — a rule that parses cleanly and can never win.
 *
 * THE BUG THIS EXISTS FOR, three times now. `.card-wide` was written to give three cards a second
 * padding, and it was declared BEFORE `.card` in the same layer. Both are single-class selectors,
 * so specificity ties and SOURCE ORDER decides — `.card` won every element that carried both, and
 * `.card-wide` applied nothing at all. Nothing failed: the CSS was valid, the class was on the
 * element, the build was clean, and the design measurement read 106 where 82 belonged. It looked
 * like a design error for three diagnoses before it turned out to be cascade.
 *
 * That failure has a shape, and the shape is decidable: TWO CLASSES THAT APPEAR TOGETHER ON ONE
 * ELEMENT, setting the SAME property, at the SAME specificity — the first one declared is dead.
 * Not "might be overridden in some cases": dead in every case, because the two always co-occur.
 *
 * But "the first is dead" is only a DEFECT one way round. `.card` losing its padding to
 * `.card-wide` is the entire purpose of `.card-wide`; that is a modifier doing its job. What makes
 * it a bug is the modifier being the one that dies. So the gate needs to know which of the pair is
 * the modifier, and the honest signal for that is the NAME: `.card-wide` extends `.card`, because
 * it is that name plus a suffix. A modifier declared above the base it modifies is always wrong;
 * a base declared above its modifier is always right.
 *
 * Pairs with no name relationship — `.tabular` and `.num` both setting `font-variant-numeric` —
 * are reported but do not fail. One of them is dead there too, and which one SHOULD win is a
 * judgement about what those classes mean, not something a name can settle.
 *
 * WHAT IT READS
 *   1. every single-class rule in `globals.css` and the properties it sets;
 *   2. every `className` string in the TSX, for which classes actually appear together.
 * A pair is a finding only when the source proves they co-occur. That is what keeps it quiet:
 * `.card` and `.card-glass` also collide in principle, and nothing ever puts both on one element.
 *
 * WHAT IT CANNOT SEE, so a green run is not read as more than it is:
 *   - a class composed at runtime (`cn(base, cond && "card-wide")` is read, a variable is not);
 *   - Tailwind's own utilities, which live in a different layer and have their own order;
 *   - a collision between a class and an inline style, or a class and a `!important`;
 *   - anything about SPECIFICITY beyond the single-class case. Two rules of different weight are
 *     a deliberate override far more often than a mistake, and flagging those would bury this.
 *
 * AND THE REVERSE DEFECT — a rule that WINS where it should lose — which this gate does not
 * cover, and which is the more dangerous of the two because it is what this whole project started
 * with: a hardcoded glow that beat the tokens. It is worth being precise about, because "not
 * covered" is not the same in each of its three forms:
 *
 *   1. A SELECTOR THAT REPAINTS A UTILITY — `.dark .text-income { color: … }`, so the class you
 *      read in the JSX is not the colour that renders. COVERED, by `check-css-overrides.mjs`,
 *      which exists because exactly that made dark income text render as the accent while the
 *      palette gate measured the tokens and reported a healthy separation.
 *   2. A LITERAL WHERE A TOKEN EXISTS — her R4, "een token verslaat een mock". Decidable by
 *      value: parse the tokens, then look for a hex or an rgb() in the source that equals one.
 *      NOT covered here; it belongs in a gate of its own and is the obvious next one to build.
 *   3. A HIGHER-SPECIFICITY RULE, or an `!important`, beating the rule that should apply. NOT
 *      decidable from source without modelling the cascade: which of the two SHOULD win is a
 *      statement about intent, and a two-class selector beating a one-class selector is a
 *      deliberate override far more often than a mistake. A gate here would be mostly noise, and
 *      the honest position is that this class is caught by MEASURING the rendered page — which is
 *      what the design audit does — rather than by reading the source.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const CSS = "src/app/globals.css";
const ROOT = "src";

/** `  .name {` at the top level of a layer — the single-class rules this checks. */
const RULE = /^ {2}\.([a-z][\w-]*)\s*\{$/;
/** `property: value;` — the shorthand/longhand distinction is deliberately not modelled. */
const DECL = /^\s*([a-z-]+)\s*:/;

/** Read every single-class rule in declaration order, with the properties it sets. */
function readRules(css) {
  const lines = css.split("\n");
  const rules = [];
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(RULE);
    if (!m) continue;
    const props = new Set();
    let depth = 1;
    for (let j = i + 1; j < lines.length && depth > 0; j++) {
      depth += (lines[j].match(/\{/g) ?? []).length;
      depth -= (lines[j].match(/\}/g) ?? []).length;
      if (depth <= 0) break;
      const d = lines[j].match(DECL);
      // `@apply` hands the properties to Tailwind, which resolves them into the same layer — the
      // rule still sets them, and a shadowed `@apply` is the same defect wearing a directive.
      if (d) props.add(d[1]);
      else if (/^\s*@apply\b/.test(lines[j])) props.add("@apply");
    }
    rules.push({ name: m[1], line: i + 1, order: rules.length, props });
  }
  return rules;
}

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(name)) out.push(p);
  }
  return out;
}

/**
 * Which pairs of classes the source puts on ONE element.
 *
 * Read out of the class strings rather than guessed: a quoted run of class names is one element's
 * list, whether it was written inline or handed to `cn()`. That is an approximation in one
 * direction only — two classes in two different arguments of the same `cn()` call are missed, so
 * the gate under-reports rather than inventing a collision.
 */
function coOccurring(files, known) {
  const pairs = new Map();
  for (const file of files) {
    const src = readFileSync(file, "utf8");
    for (const m of src.matchAll(/["'`]([a-z0-9 :[\]()/.\-!]{4,400})["'`]/g)) {
      const classes = m[1].split(/\s+/).filter((c) => known.has(c));
      for (let i = 0; i < classes.length; i++) {
        for (let j = i + 1; j < classes.length; j++) {
          if (classes[i] === classes[j]) continue;
          const key = [classes[i], classes[j]].sort().join(" + ");
          if (!pairs.has(key)) pairs.set(key, relative(".", file));
        }
      }
    }
  }
  return pairs;
}

const rules = readRules(readFileSync(CSS, "utf8"));
const byName = new Map(rules.map((r) => [r.name, r]));
const pairs = coOccurring(walk(ROOT), new Set(byName.keys()));

/**
 * Unrelated collisions already put to the designer, with where.
 *
 * A standing notice nobody has to act on becomes wallpaper, and then it stops being read at all —
 * which is the failure mode of every "known issue" list. So a collision here is either RAISED, in
 * which case it names where the question lives, or it is not, in which case the run says so. The
 * question itself is hers: which of two classes should win is about what they MEAN.
 */
const RAISED = new Map([["num+tabular", "put to the designer, 2 August 2026"]]);

const findings = [];
const unrelated = [];
for (const [key, where] of pairs) {
  const [a, b] = key.split(" + ").map((n) => byName.get(n));
  if (!a || !b) continue;
  const shared = [...a.props].filter((p) => b.props.has(p));
  if (!shared.length) continue;
  const [first, second] = a.order < b.order ? [a, b] : [b, a];
  /* Does the DEAD one extend the winner's name? Then it is a modifier that can never modify. The
     other way round is a base being modified, which is the point. */
  const extendsWinner = first.name.startsWith(`${second.name}-`);
  const related = extendsWinner || second.name.startsWith(`${first.name}-`);
  const row = { dead: first, winner: second, shared, where };
  if (extendsWinner) findings.push(row);
  else if (!related) unrelated.push(row);
}

if (findings.length) {
  console.error(`[css-shadowed] ${findings.length} rule(s) that can never win:`);
  for (const f of findings) {
    console.error(
      `  - .${f.dead.name} (${CSS}:${f.dead.line}) is declared before .${f.winner.name} ` +
        `(:${f.winner.line})\n      both set: ${f.shared.join(", ")}\n      and both are on one ` +
        `element in ${f.where}`,
    );
  }
  console.error(
    "\nSame specificity, so source order decides and the LATER rule wins — the earlier one\n" +
      "applies nothing, silently. Move the modifier below the base it modifies. Adding\n" +
      "!important is not the fix: it wins the next collision too, including the ones you want\n" +
      "to lose.",
  );
  process.exit(1);
}

console.log(
  `[css-shadowed] ${rules.length} single-class rule(s), ${pairs.size} pair(s) that share an ` +
    `element; no modifier is declared above its base`,
);
if (unrelated.length) {
  const fresh = unrelated.filter((f) => !RAISED.has([f.dead.name, f.winner.name].sort().join("+")));
  console.log(
    `  ${unrelated.length} collision(s) between UNRELATED names. One of each pair is dead too, ` +
      `but\n  which one SHOULD win is a judgement about what the classes mean — so these are ` +
      `questions\n  for the designer, not defects:`,
  );
  for (const f of unrelated) {
    const key = [f.dead.name, f.winner.name].sort().join("+");
    const note = RAISED.get(key) ?? "NOT YET RAISED";
    console.log(`    .${f.dead.name} loses ${f.shared.join(", ")} to .${f.winner.name}  — ${note}`);
  }
  if (fresh.length) {
    console.log(
      `\n  ${fresh.length} of those has not been put to the designer. Ask, then add it to RAISED\n` +
        "  in this file — otherwise it becomes wallpaper, which is how a standing notice dies.",
    );
  }
}
console.log(
  "  why this gate exists: `.card-wide` sat above `.card`, tied on specificity, lost on source\n" +
    "  order, and applied NOTHING. Valid CSS, class present, build clean — and three diagnoses\n" +
    "  spent on a design error that was cascade.",
);
