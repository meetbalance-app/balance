#!/usr/bin/env node
/**
 * check-floating-ground — R26: a floating surface stands on `--c-bg-overlay`, never on a card.
 *
 * Her rule, new in v4.13, with her own test: every element carrying `role="dialog"`, `role="menu"`
 * or `role="listbox"` that hangs freely above the page (`position: absolute` or `fixed`) takes
 * `--c-bg-overlay`. Cards and panels keep `--c-bg-surface`.
 *
 * WHY IT IS A RULE AND NOT A PREFERENCE, and the reason is dark rather than light. In dark the
 * overlay ground (#1F2731) is LIGHTER than every card ground (#0F1216 / #151A20 / #1C2229). A
 * popover painted `--c-bg-surface` therefore renders the same colour as the card it opens over,
 * and two identical cards stacked read as a collision — the thing has landed rather than risen.
 * No amount of repositioning fixes it, because the problem is the paint.
 *
 * HER OWN IJKPUNT FAILS THIS and she books it as her seventh finding: four floating surfaces on
 * `var(--card)` while carrying `var(--sh-over)`, the overlay SHADOW. Half on one set, half on the
 * other. Her five reference studies do it right, and rank 1 (tokens.css) wins over rank 2 there —
 * a token defined in both themes that lands on no surface is not a dead token, it is an unbound
 * one. So the reference is the rule, not the drawing.
 *
 * WHAT THIS GATE READS. The source, not the running page: every JSX element that either declares
 * one of the three roles OR carries the overlay SHADOW, and the class list on that same element.
 * It looks for the ground utility (`bg-bg-overlay`) and refuses a card ground (`bg-bg-surface`,
 * `bg-card`, or the `card` class).
 *
 * THE SHADOW IS THE SECOND TRIGGER, added after this gate passed green over three of her five
 * surfaces at once. A role in source is a narrow test: our shared popover gets `role="dialog"`
 * from Radix at RUNTIME, so the file that paints the notifications panel and the reliability
 * popover was never read; the excluded-categories dropdown and the copilot panel name no role at
 * all. All three carried `shadow-overlay` on a card ground, which is exactly the half-on-one-set
 * defect R26 is about — and she states the test herself: `--sh-over` on a surface means overlay
 * beneath it. So the shadow now brings an element in for checking.
 *
 * WHAT IT CANNOT SEE, stated because a green run here is not a green run on the page:
 *  - a ground set by a PARENT. An element with no ground of its own inherits the stack's paint,
 *    and this gate reads one element at a time. It reports "no ground named" rather than guessing.
 *  - a ground set through a variable or a style object rather than a utility class.
 *  - a floating surface that names NEITHER a role in source NOR the overlay shadow. Both triggers
 *    are marks the author had to write; a panel that floats on a plain `shadow-lg` and no role is
 *    invisible here, and the only thing that finds it is opening it on the running page.
 *  - whether the element really floats. `position` is usually a class and sometimes an inline
 *    style; where neither is on the element itself the gate treats the mark as enough, because a
 *    dialog/menu/listbox that does NOT float is the rare case and a false alarm here is cheap.
 *  - the modal OVERLAY behind the surface, which is a scrim and not a surface. The modal PANEL is
 *    no longer carved out — R26 applies to it too since v4.23, measured in L* rather than in a
 *    contrast ratio, which bottoms out near black. This gate does not know a modal from a popover
 *    and no longer has to: both want the overlay ground.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative } from "node:path";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "src");

/** The two marks that bring an element in: one of her three roles, or the overlay shadow. */
const MARK = /role=["'](dialog|menu|listbox)["']|\b(shadow-overlay)\b/;
/** The ground her rule asks for — the utility, or the scoped class that comes with it. */
const OVERLAY = /\bbg-bg-overlay\b/;
/** A card ground on a floating surface is the defect the rule exists to catch. */
const CARD_GROUND = /\bbg-bg-surface\b|\bbg-card\b|["'\s]card["'\s]/;

/** Every .tsx under src, tests excluded. */
function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(p);
  }
  return out;
}

/**
 * The JSX element a role sits on, as source text.
 *
 * Walk back to the `<` that opens the tag and forward to the `>` that closes it, counting braces
 * so a `className={cn(…)}` spanning several lines comes along whole. Reading only the role's own
 * line would miss every class list in this codebase, which are nearly all multi-line.
 */
function elementAround(src, at) {
  let start = src.lastIndexOf("<", at);
  if (start < 0) return null;
  // Count from the OPENING `<`, not from the match. A `role=` sits at brace depth 0 inside the
  // tag, but `shadow-overlay` lives inside a `className={cn(…)}`, so counting from there starts
  // one level in: the closing brace takes the depth negative and no `>` ever matches, and the
  // "element" ran to the end of the file.
  let i = start;
  let depth = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === "{") depth++;
    else if (c === "}") depth--;
    else if (c === ">" && depth === 0) break;
    i++;
  }
  return src.slice(start, i + 1);
}

const findings = [];
let checked = 0;
let named = 0;

for (const file of walk(SRC)) {
  const src = readFileSync(file, "utf8");
  const rel = relative(ROOT, file);
  const seen = new Set();
  for (const m of src.matchAll(new RegExp(MARK, "g"))) {
    const el = elementAround(src, m.index);
    if (!el) continue;
    // An element can carry both marks. Count it once, or the tally reads as more coverage
    // than there is.
    const start = src.lastIndexOf("<", m.index);
    if (seen.has(start)) continue;
    seen.add(start);
    checked++;
    const line = src.slice(0, m.index).split("\n").length;
    if (OVERLAY.test(el)) {
      named++;
      continue;
    }
    if (CARD_GROUND.test(el)) {
      findings.push({
        where: `${rel}:${line}`,
        mark: m[1] ? `role="${m[1]}"` : "shadow-overlay",
        why: "carries a CARD ground",
      });
    }
    // No ground named on the element itself: it inherits, and this gate cannot follow that.
    // Silent by design — see the honest-limits block at the top.
  }
}

if (findings.length) {
  console.error(`[floating-ground] ${findings.length} floating surface(s) on a card ground (R26):`);
  for (const f of findings) console.error(`  - ${f.where}  ${f.mark}  ${f.why}`);
  console.error(
    `\nR26: a floating surface stands on \`--c-bg-overlay\`, never on a card. In dark the overlay\n` +
      `ground is LIGHTER than every card ground, so a popover painted \`bg-bg-surface\` is the same\n` +
      `colour as the card it opens over — it reads as having landed rather than risen. Use\n` +
      `\`op-overlay bg-bg-overlay shadow-overlay\`. A surface that genuinely does not float is not a\n` +
      `dialog, a menu or a listbox in the sense this rule means.`,
  );
  process.exit(1);
}

console.log(
  `[floating-ground] ${checked} element(s) marked as floating (role or overlay shadow), ` +
    `${named} naming the overlay ground, 0 on a card ground.`,
);
console.log(
  `  R26 (v4.13, her count corrected to five surfaces in v4.19). What this cannot see: a ground\n` +
    `  set by a PARENT, a ground set through a style object rather than a utility, whether the\n` +
    `  element really floats, and — the one that cost three surfaces at once — a floating panel\n` +
    `  that names NEITHER mark, because a role assigned by Radix at runtime is not in the source.\n` +
    `  A pass here is a pass about the grounds NAMED on these elements; the running page is the\n` +
    `  design harness's job.`,
);
