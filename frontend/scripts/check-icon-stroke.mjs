#!/usr/bin/env node
/**
 * A LUCIDE SHAPE MAY NOT TAKE THE DESIGNER'S STROKE NUMBER RAW.
 *
 * Her numbers are painted widths at the row's 16px. Lucide draws on a 24-unit grid, so a shape
 * rendered at 16px paints its `strokeWidth` at two thirds: `strokeWidth={1.3}` comes out at
 * **0.87px**, a third lighter than the 1.30 she specified. `stroke16()` (`src/lib/icon-stroke.ts`)
 * does the conversion — `stroke16(1.3)` is 1.95, which paints 1.30.
 *
 * THE FAILURE MODE IS THE EXPENSIVE KIND: the code reads as if it followed the spec exactly, and
 * every icon in the component is visibly lighter than the drawing. Nothing renders wrong, nothing
 * throws, and a reviewer comparing the number in the JSX against the number in the spec finds them
 * equal. `design-system.md` predicted it in August — "not yet applied everywhere" — and nine sites
 * were still on the raw number on 9 September, one of them inside the chrome row the same document
 * calls settled at 1.30px painted.
 *
 * WHAT IS NOT A VIOLATION, and both matter or this gate would be noise:
 *
 *  · The `Row*` shapes in `components/ui/row-icons.tsx` are drawn on viewBox 16 themselves, so
 *    the raw number is already the painted one. Running them through `stroke16()` would paint the
 *    stroke half again too thick — the mirror of the bug this gate catches.
 *  · A chart primitive (`<Line strokeWidth={1.3}>` in Recharts) is a drawn line, not a glyph on a
 *    grid. It has no viewBox to correct for.
 *
 * SO THE TEST IS THE IMPORT PLUS ONE NUMBER, and the number is measured rather than chosen.
 * `stroke16(1.3)` appears 49 times in this tree — it is THE painted figure the design system
 * specifies for an icon — so a lucide shape carrying a bare `1.3` is a wrap that was missed.
 *
 * A FIRST CUT OF THIS GATE FLAGGED ANY BARE NUMBER and reported 79 sites. Almost all of them are
 * legitimate: a `Check` at 2.2 or a `ChevronDown` at 2.4 is a weight chosen for that icon at that
 * size, not an attempt to apply her 1.30 painted. A gate that reports 79 good sites is a gate
 * somebody switches off.
 *
 * 1.4 WAS RECORDED HERE AS AN OPEN QUESTION AND IS NOW A SECOND RULE. `stroke16(1.4)` had 28 uses
 * and five lucide shapes carried a bare 1.4 (`Inbox`, `ShoppingBag`, `X`, `Tag`, `Info`). Whether
 * that was a missed wrap or a second deliberate weight was a question for the designer, and a gate
 * must not answer such a question by failing — so it was listed, counted, and left alone.
 *
 * SHE ANSWERED IT ON 9 SEPTEMBER 2026, and the answer is no: *"een dikte die niemand kan aanwijzen
 * is geen dikte — het is een tweede getal."* 1.30 against 1.40 on a 16px glyph is seven per cent,
 * which on a stroke of one and a half pixels is a rounding difference in the paint rather than a
 * heavier icon. All 33 sites went to 1.30. Her own note on what to do when such a glyph reads too
 * light beside its word: change its INK, never its stroke.
 *
 * So RULE 2 is that 1.4 is retired — `stroke16(1.4)` anywhere, and a bare 1.4 on a lucide shape.
 * It is gated rather than merely written down because that is this rule's own history: 1.4 reached
 * 33 sites while the number nobody had ruled on looked exactly like the number that was ruled on.
 * The two chart primitives keep theirs and are not counted, for the reason given above: a drawn
 * line sits on no grid, so it is neither a missed wrap nor a retired weight.
 *
 * RULE 2 DOES NOT GENERALISE TO THE OTHER WEIGHTS, and that boundary is measured rather than
 * assumed: `stroke16` also carries 1.5, 1.6, 1.7, 1.8 and 2 in this tree. Those were never the
 * question, and her reason does not reach them — 1.6 is 23% heavier than 1.3 and 1.8 is 38%, which
 * is a difference you can point at. Only 1.4 is retired.
 *
 * Runs standalone: cd frontend && node scripts/check-icon-stroke.mjs
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const SRC = join(ROOT, "src");

/**
 * Sites that cannot be repaired from here, with the reason. NOT an allowlist — an entry that stops
 * matching fails too, so a repair deletes its line.
 */
export const DEFERRED = [
  /* EMPTY, and it held one entry for the length of an afternoon. The two `Shield` icons in the
     Safe-to-spend card sat behind the money guard, so the session could not reach them; the
     maintainer ran the apply script and they are wrapped now. The list only shrinks: an entry that
     stops matching fails this gate too, so removing this block is what PROVES the repair landed
     rather than a claim that it did. */
];

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (/\.tsx$/.test(name) && !name.includes(".test.")) out.push(full);
  }
  return out;
}

/** The painted stroke the design system specifies for an icon; a bare one is a missed wrap. */
export const PAINTED = 1.3;

/** The weight she retired on 9 September 2026 — RULE 2. Not a second thickness, a second number. */
export const RETIRED = 1.4;

/** Every lucide component in one file carrying the painted number raw. PURE. */
export function rawStrokesIn(source, file) {
  return bareStrokesIn(source, file, PAINTED);
}

/**
 * Every site still carrying the retired weight, in both forms it can take. PURE.
 *
 * The wrapped form is the common one and is a plain text match: `stroke16(1.4)` is wrong wherever
 * it appears, including inside a comment that quotes the arithmetic of a stroke it describes —
 * a comment holding the old answer is how the retired number survives a sweep of the JSX.
 */
export function retiredWeightsIn(source, file) {
  const out = bareStrokesIn(source, file, RETIRED).map((site) => ({ ...site, form: "bare" }));
  source.split("\n").forEach((line, index) => {
    const hits = line.match(/stroke16\(1\.4\)/g)?.length ?? 0;
    for (let n = 0; n < hits; n += 1) {
      out.push({ file, line: index + 1, icon: "stroke16", value: RETIRED, form: "wrapped" });
    }
  });
  return out.sort((a, b) => a.line - b.line);
}

function bareStrokesIn(source, file, wanted) {
  const lucide = new Set();
  for (const block of source.matchAll(/import\s*\{([^}]*)\}\s*from\s*"lucide-react"/g)) {
    for (const name of block[1].split(",")) {
      const clean = name
        .trim()
        .split(/\s+as\s+/)[0]
        ?.trim();
      if (clean)
        lucide.add(
          name.trim().includes(" as ")
            ? name
                .trim()
                .split(/\s+as\s+/)[1]
                .trim()
            : clean,
        );
    }
  }
  /* A COMPONENT TYPED `LucideIcon` IS ONE TOO, whatever the caller renamed it to. `kpi-hero.tsx`
     takes `icon: LucideIcon` as a prop and destructures it as `icon: Icon`, so the JSX reads
     `<Icon strokeWidth={1.3}>` and a scan for lucide IMPORT names alone never sees it. Both
     halves are read: the prop names that carry the type, then whatever each is renamed to. */
  const typedProps = new Set([...source.matchAll(/(\w+)\s*:\s*LucideIcon\b/g)].map((m) => m[1]));
  for (const prop of typedProps) {
    lucide.add(prop);
    for (const renamed of source.matchAll(new RegExp(`\\b${prop}\\s*:\\s*([A-Z]\\w*)`, "g"))) {
      if (renamed[1] !== "LucideIcon") lucide.add(renamed[1]);
    }
  }

  /* THE TAG IS READ TO ITS CLOSING BRACKET, not to the end of its first line. A single-line regex
     was the first version and it missed every element written across several lines — which is
     most of them here, since an icon usually carries a size, a stroke and a className. Found by
     falsifying: reverting a repair produced a green run because the reverted element happened to
     be multi-line. A gate that only sees the tidy half of the tree protects the tidy half. */
  const out = [];
  const lines = source.split("\n");
  lines.forEach((line, index) => {
    for (const open of line.matchAll(/<([A-Z]\w*)(?![\w-])/g)) {
      const name = open[1];
      if (!lucide.has(name)) continue;
      let tag = line.slice(open.index);
      let cursor = index;
      while (!/\/?>/.test(tag) && cursor - index < 12 && cursor + 1 < lines.length) {
        cursor += 1;
        tag += "\n" + lines[cursor];
      }
      tag = tag.slice(0, tag.search(/\/?>/) + 2);
      const stroke = tag.match(/\sstrokeWidth=\{(\d+(?:\.\d+)?)\}/);
      if (!stroke || Number(stroke[1]) !== wanted) continue;
      out.push({ file, line: index + 1, icon: name, value: Number(stroke[1]) });
    }
  });
  return out;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const found = [];
  const retired = [];
  for (const full of walk(SRC)) {
    const source = readFileSync(full, "utf8");
    const name = relative(ROOT, full);
    found.push(...rawStrokesIn(source, name));
    retired.push(...retiredWeightsIn(source, name));
  }

  const key = (f) => `${f.file}|${f.icon}`;
  const deferred = new Map(DEFERRED.map((d) => [`${d.file}|${d.icon}`, d]));
  const counted = new Map();
  const fresh = [];
  for (const site of found) {
    if (!deferred.has(key(site))) fresh.push(site);
    else counted.set(key(site), (counted.get(key(site)) ?? 0) + 1);
  }
  const stale = [...deferred.values()].filter(
    (d) => (counted.get(`${d.file}|${d.icon}`) ?? 0) !== d.count,
  );

  console.log(
    `[icon-stroke] ${found.length} lucide shape(s) carrying the painted ${PAINTED} raw; ` +
      `${retired.length} on the retired ${RETIRED}; ` +
      `${DEFERRED.reduce((n, d) => n + d.count, 0)} deferred with a reason`,
  );
  for (const d of DEFERRED) console.log(`  DEFERRED  ${d.file}  ${d.icon} ×${d.count}  — ${d.why}`);

  if (fresh.length) {
    console.error(
      `\n[icon-stroke] ${fresh.length} lucide shape(s) painting a lighter line than the spec:`,
    );
    for (const f of fresh) {
      console.error(
        `  ${f.file}:${f.line}  <${f.icon} strokeWidth={${f.value}}>  paints ${(f.value * 2) / 3}px`,
      );
    }
    console.error(
      "\nWrap the number: `strokeWidth={stroke16(1.3)}`. Lucide draws on 24 units, so the raw\n" +
        "number paints two thirds of itself at 16px. A shape drawn on viewBox 16 (the `Row*` set)\n" +
        "takes the number straight and must NOT be wrapped.",
    );
  }
  if (stale.length) {
    console.error(`\n[icon-stroke] ${stale.length} deferred entry/entries no longer match:`);
    for (const d of stale) console.error(`  ${d.file}  ${d.icon}  recorded ${d.count}×`);
    console.error("\nA repaired site deletes its line here; the list only shrinks.");
  }
  if (retired.length) {
    console.error(`\n[icon-stroke] ${retired.length} site(s) still on the retired ${RETIRED}:`);
    for (const r of retired) {
      console.error(
        r.form === "wrapped"
          ? `  ${r.file}:${r.line}  stroke16(${RETIRED})`
          : `  ${r.file}:${r.line}  <${r.icon} strokeWidth={${RETIRED}}>  paints ${(r.value * 2) / 3}px`,
      );
    }
    console.error(
      `\n1.4 is not a second weight — her ruling of 9 September 2026. Wrapped sites take\n` +
        "`stroke16(1.3)`; a bare one on a lucide shape takes the same wrapped form, because a bare\n" +
        "1.3 paints 0.87px. A glyph that reads too light beside its word takes darker INK, never a\n" +
        "heavier stroke. The two chart primitives are not counted: a drawn line sits on no grid.",
    );
  }
  if (!fresh.length && !stale.length && !retired.length)
    console.log(
      "[icon-stroke] OK — every lucide stroke is corrected for its grid, and 1.4 is gone.",
    );
  if (fresh.length || stale.length || retired.length) process.exit(1);
}
