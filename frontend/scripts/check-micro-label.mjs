#!/usr/bin/env node
/**
 * check-micro-label — a small uppercase label uses the one class, and that class still means
 * 10.5px / .09em / 500 (R28).
 *
 * WHY A GATE AND NOT A DOCUMENTED RULE. R28 has been written down since round 7 and its own
 * closing line said "Not gated." Between then and now the rule reached 140 call sites — and it
 * reached them one hand-rolled className at a time before `.label-micro` existed, which is how
 * issue #261 opened with 129 non-compliant sites. Every one of those was somebody typing
 * `text-[10.5px] uppercase tracking-wide font-semibold` because that is what the label next to it
 * looked like. A rule that is only prose regrows the moment a new card is built beside an old one.
 *
 * THE ONE THING THAT MAKES THIS CHEAP TO ENFORCE: nothing reads `.label-micro` — no test, no
 * snapshot, no other rule. One edit at globals.css:814 silently moves all 140 sites at once. So the
 * class definition is checked here too, which is the half a className scan cannot see.
 *
 * WHAT IT READS.
 *
 *   RULE 1 · MICRO-LABEL-CLASS — an element whose className carries `uppercase` together with a
 *   type size of 11.5px or smaller, but neither `label-micro` nor `label-group`. The size may sit
 *   on the same element or on an ancestor className within a short window: the commonest real form
 *   is a sized wrapper with an uppercase badge three lines inside it, and a single-line scan misses
 *   exactly that (it is the case the issue's own heuristic missed).
 *
 *   RULE 2 · MICRO-LABEL-OVERRIDE — an element that carries the class AND a size utility. The
 *   utilities layer beats the components layer, so `label-micro text-[9px]` renders at 9px: the
 *   class is present, the rule is not, and every reader of the class list is misled. A COLOUR
 *   utility on top is the sanctioned modifier and is never reported — that is what moving the
 *   class into @layer components was for.
 *
 *   RULE 3 · MICRO-LABEL-DEFINITION — `.label-micro` in globals.css still sets 10.5px, the shared
 *   `--label-tracking`, and weight 500. Without this the other two rules pass while the thing they
 *   point at has quietly become something else.
 *
 * WHAT IT CANNOT SEE, stated so a green run is not mistaken for a proof.
 *
 *   · A micro-label that has LOST its uppercase. `report-print-document.tsx` rendered FIVE eyebrows
 *     at 10.5–11.5px, `tracking-wide`, muted, in sentence case — structurally micro-labels, and
 *     this gate cannot say so, because whether an eyebrow is a micro-label is a design question
 *     about the rendered page and not a fact in a class list. It was asked rather than guessed, and
 *     she answered on 9 September 2026: yes, and the reason settles it without anyone arguing about
 *     what looks better on paper — *"de bouwer is een voorvertoning van de PDF. Wijken die twee af,
 *     dan is de voorvertoning per definitie fout."* All five carry `.label-micro` now, so RULE 1
 *     covers them from here; the blind spot itself is unchanged and the next one will need asking
 *     too. (This count read EIGHT and was written by hand. Measured on 9 September: five.)
 *   · A size arriving through a shared component or a variable className.
 *   · WHICH OF THE TWO RUNGS a label takes. Her test as of 9 September 2026 is DURATION, not kind:
 *     a label that stands there permanently is 10.5px `.label-micro`, one that appears over the
 *     work and goes away is 9px `.label-group`. The old table named a drawer, a popover and a card
 *     head, and those were examples that got read as the rule — which is why a settings sidebar and
 *     a Radix listbox fit "neither cleanly" for three weeks. This gate still checks that a label
 *     uses ONE OF THE TWO, never which.
 *
 *     SHE OFFERED A GATE FOR THE OTHER HALF AND IT WAS MEASURED AND DECLINED. Her words: a popover
 *     tree may carry no `.label-micro` and a permanent surface no `.label-group`, *"zodra jullie
 *     die twee bomen kunnen aanwijzen. Kan dat niet betrouwbaar: laat het dan zoals het is. Liever
 *     geen poort dan een poort die gokt."* They cannot be pointed at from a static scan, and the
 *     tree was counted rather than argued about: SEVEN files carry both rungs at once —
 *     `kpi-hero.tsx` (5 and 1), `accounts-panel.tsx` (4 and 2), `template-library.tsx` (4 and 1),
 *     `settings-page.tsx`, `scope-chip.tsx`, `safe-to-spend-card.tsx`, `spend-pulse.tsx` — each
 *     holding a label on a card and one in a drawer beneath the same roof, so a rule keyed on the
 *     FILE misjudges every one of them. Nor does the element help: `PageHead` is one component
 *     whose eyebrow renders on eleven different pages, and `scope-chip.tsx` picks its own rung
 *     from a prop. What a thing renders INTO is decided by its caller and by a portal at runtime.
 *     So there is no such gate, deliberately, and this paragraph is why.
 *   · `<input>` and `<textarea>`: an uppercase transform there normalises what the reader types.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = "src";
const CSS = "src/app/globals.css";

/** R28's own ceiling: above 11.5px a label is a heading, not a micro-label. */
const MICRO_CEILING = 11.5;

const LABEL_CLASS = /\b(?:label-micro|label-group)\b/;
const UPPERCASE = /\buppercase\b/;
/** `text-[10.5px]`, plus the two named steps that land inside the range. */
const SIZE_UTILITY = /\btext-\[(\d+(?:\.\d+)?)px\]|\b(text-xs|text-caption)\b/g;
const NAMED_SIZES = { "text-xs": 12, "text-caption": 11.5 };
/** Any size utility at all, for RULE 2 — including the ones above the ceiling. */
const ANY_SIZE =
  /\btext-\[(?:\d+(?:\.\d+)?)(?:px|rem)\]|\b(?:text-xs|text-sm|text-base|text-caption)\b/;
const HAND_ROLLED = /\btracking-\[|\btracking-(?:wide|wider|widest)\b|\bfont-(?:semibold|bold)\b/;
const FORM_CONTROL = /<(?:input|textarea)\b/;

/**
 * Lines, not characters. A sized wrapper and the badge inside it are two or three lines apart;
 * eight lines down is usually a different block, and a gate that reaches too far reports the wrong
 * site — which is how a gate gets switched off rather than fixed.
 */
const ANCESTOR_WINDOW = 4;

/**
 * THE SIX SITES THAT WAITED ON THE DESIGNER — issue #261, answered 2026-08-24.
 *
 * Adopting the class at any of them changed what the reader sees, so none was an engineer's call.
 * Three questions covered all six, and her answer settled them together:
 *
 *   Q1 · THE COLOUR — `--c-text-muted`, and `.09em` confirmed. Both classes already set that ink
 *        themselves, so the two sites carrying it at partial alpha (`/70`, `/60`) simply stop
 *        overriding it. The `--ink3` mention that made this a question was stale and she retracted
 *        it herself.
 *   Q2 · THE SHRINK — yes, all four 11.5px sites go to 10.5. On the shared phone `Label` that was
 *        already the de facto norm: seven of its nine callers forced `!text-[10.5px]` themselves.
 *   Q3 · THE GROUND, which surfaced while building this gate: a settings sidebar nav and a Radix
 *        listbox fit neither of the two live grounds. No third one was needed. Her ORIGINAL count
 *        carried a third row — panel section with no card around it, 9.5px — which collapsed into
 *        the drawer/popover row when the two classes were built, because 9 and 9.5 are not
 *        tellable apart by eye. The sidebar heading IS that panel section; a listbox that opens
 *        over the page IS the popover the row already names. Both take `.label-group`, and her
 *        `regels-waarom.md` R28 §1b now says so in the definition.
 *
 *        HALF OF Q3 WAS REVERSED ON 9 SEPTEMBER 2026, and by her, on a test that did not exist in
 *        August. Asked again which ground takes which rung, she answered that the question was the
 *        wrong shape: not card against drawer but PERMANENT against TRANSIENT. A label that stands
 *        there always is 10.5px; one that appears over the work and goes away is 9px. So the
 *        settings sidebar is `.label-micro` now — *"hij staat er altijd, hij ligt in de bladspiegel
 *        (…) dat is een kaartkop met een andere omtrek"* — and the listbox keeps `.label-group`,
 *        which is the answer August reached for it by a route that happened to arrive. The August
 *        reasoning is kept above rather than rewritten: it is the record of how a table of examples
 *        gets read as a rule, which is the failure her new test removes.
 *
 * WHAT IS LEFT IS NOT A DESIGN QUESTION. The accounts panel is a mechanically protected path, so
 * its one-word fix reaches main as a patch through the maintainer rather than through this branch.
 *
 * They are LISTED rather than skipped: a silent allowlist is how a rule regrows behind a green
 * gate. Every run prints them, and a site that is fixed without being removed from this list fails
 * the gate — an allowlist that cannot go stale is the only kind worth having.
 */
const DEFERRED = new Map([
  /* EMPTY SINCE 2026-08-24, and it is meant to stay that way. All six sites are on one of her two
     classes now.

     ANSWERED 2026-08-24, and five of the six went with the answer. She ruled all four 11.5px
     sites down to 10.5, and gave the two that fit neither ground their home: her own original
     count carried a THIRD row — panel section with no card around it, 9.5px — which collapsed
     into the drawer/popover row when the two live classes were built, because 9 and 9.5 are not
     tellable apart by eye. A settings sidebar heading IS that panel section; a listbox that opens
     over the page IS the popover the row already names. Both take `.label-group`. Her
     `regels-waarom.md` R28 §1b now says so.

     ONE LEFT, and it waits on a patch rather than on her: the accounts panel is a mechanically
     protected path, so the one-word fix reaches main through the maintainer. */
]);

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx$/.test(name)) out.push(p);
  }
  return out;
}

/** Every type size named on one line, resolved to pixels. */
function sizesOn(line) {
  const out = [];
  for (const m of line.matchAll(SIZE_UTILITY)) {
    if (m[1]) out.push(parseFloat(m[1]));
    else if (m[2]) out.push(NAMED_SIZES[m[2]]);
  }
  return out;
}

const findings = [];
let adopted = 0;

for (const file of walk(ROOT)) {
  const lines = readFileSync(file, "utf8").split("\n");

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const hasClass = LABEL_CLASS.test(line);
    if (hasClass) adopted++;

    // RULE 2 — the class is there, and a size utility silently overrules it.
    if (hasClass && ANY_SIZE.test(line)) {
      findings.push({
        rule: "MICRO-LABEL-OVERRIDE",
        file: relative(".", file),
        line: i + 1,
        text: line.trim().slice(0, 96),
        fix: "the utilities layer beats @layer components, so this renders at the utility's size — use `label-group` for 9px, or drop the size",
      });
      continue;
    }
    if (hasClass) continue;

    // RULE 1 — uppercase at micro size, with no label class anywhere on the element.
    if (!UPPERCASE.test(line)) continue;
    if (FORM_CONTROL.test(line)) continue;

    let sizes = sizesOn(line);
    if (!sizes.length) {
      // The size may sit on a wrapper a few lines up. Stop at the first ancestor that names one:
      // a nearer size is the one that applies, so a farther match would report the wrong reason.
      for (let j = i - 1; j >= Math.max(0, i - ANCESTOR_WINDOW); j--) {
        const up = sizesOn(lines[j]);
        if (up.length) {
          sizes = up;
          break;
        }
      }
    }
    if (!sizes.length) continue;
    if (Math.min(...sizes) > MICRO_CEILING) continue;

    findings.push({
      rule: "MICRO-LABEL-CLASS",
      file: relative(".", file),
      line: i + 1,
      text: line.trim().slice(0, 96),
      fix: HAND_ROLLED.test(line)
        ? "hand-rolled tracking/weight — replace them and the size with `label-micro`"
        : "add `label-micro` (10.5px) or `label-group` (9px) and drop the size + uppercase",
    });
  }
}

// RULE 3 — the definition the other two rules point at.
const css = readFileSync(CSS, "utf8");
const block = css.match(/\.label-micro\s*\{([\s\S]*?)\n\s*\}/);
const definition = [];
if (!block) {
  definition.push("`.label-micro` is not defined in globals.css at all");
} else {
  const body = block[1];
  if (!/font-size:\s*10\.5px/.test(body))
    definition.push("`.label-micro` no longer sets font-size: 10.5px");
  if (!/letter-spacing:\s*var\(--label-tracking\)/.test(body))
    definition.push("`.label-micro` no longer takes its tracking from `--label-tracking`");
  if (!/font-weight:\s*500/.test(body))
    definition.push("`.label-micro` no longer sets font-weight: 500");
  if (!/text-transform:\s*uppercase/.test(body))
    definition.push("`.label-micro` no longer sets text-transform: uppercase");
}
if (!/--label-tracking:\s*0?\.09em/.test(css))
  definition.push("`--label-tracking` is no longer .09em");

// Split the findings against the deferred list, and catch a list that has gone stale in either
// direction: a deferred site that is now fixed, or one whose line has moved.
const seen = new Set();
const open = [];
for (const f of findings) {
  const key = `${f.file}:${f.line}`;
  if (DEFERRED.has(key)) seen.add(key);
  else open.push(f);
}
const stale = [...DEFERRED.keys()].filter((k) => !seen.has(k));

if (open.length || definition.length || stale.length) {
  if (stale.length) {
    console.error(
      `[micro-label] ${stale.length} deferred site(s) no longer report — the list has gone stale:`,
    );
    for (const s of stale) console.error(`  - ${s}  (${DEFERRED.get(s)})`);
    console.error(
      "\nEither the site was fixed — remove its line from DEFERRED — or it moved, in which case\n" +
        "the line number needs updating. A deferred entry that matches nothing hides the next one.",
    );
  }
  if (definition.length) {
    console.error(`[micro-label] R28's definition has moved:`);
    for (const d of definition) console.error(`  - ${d}`);
    console.error(
      "\nNothing else reads this class, so one edit here moves every adopting site at once.\n" +
        "If the change is deliberate, R28 in docs/rules/design-system.md moves with it.",
    );
  }
  if (open.length) {
    console.error(
      `${definition.length || stale.length ? "\n" : ""}[micro-label] ${open.length} site(s) off R28:`,
    );
    for (const f of open)
      console.error(`  - ${f.rule}  ${f.file}:${f.line}\n      ${f.text}\n      → ${f.fix}`);
    console.error(
      "\nR28: a small uppercase label is 10.5px / .09em / 500, and says so by carrying\n" +
        "`label-micro` — or `label-group` at 9px on a drawer, a popover or a panel section with\n" +
        "no card around it. Which GROUND a label sits on is the designer's call and is not\n" +
        "checked here; that it uses one of the two classes rather than a hand-rolled copy is.",
    );
  }
  process.exit(1);
}

console.log(`[micro-label] ${adopted} label(s) on R28's class; none hand-rolled, none overridden`);
if (DEFERRED.size) {
  console.log(`  ${DEFERRED.size} site(s) DEFERRED — with the reason each one is waiting (#261):`);
  for (const [site, why] of DEFERRED) console.log(`    · ${site}  ${why}`);
} else {
  console.log("  Nothing deferred: every site is on `label-micro` or `label-group` (#261).");
}
console.log(
  "  The definition still reads 10.5px / var(--label-tracking) = .09em / 500 / uppercase.\n" +
    "  NOT CHECKED, deliberately: a micro-label that has lost its uppercase (the five in\n" +
    "  report-print-document.tsx were asked about and are on the class since 9 September, but\n" +
    "  the blind spot is unchanged), a size arriving through a shared component, and WHICH of\n" +
    "  the two rungs a label takes — permanent is 10.5px, transient is 9px, and neither the\n" +
    "  file nor the element can say which, so there is no gate for it. Her call, measured.",
);
