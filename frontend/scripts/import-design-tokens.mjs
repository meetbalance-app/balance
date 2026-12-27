#!/usr/bin/env node
/**
 * import-design-tokens — convert a designer token file into the shipped token format.
 *
 *   node scripts/import-design-tokens.mjs <tokens.css>            # report only (default)
 *   node scripts/import-design-tokens.mjs <tokens.css> --write    # rewrite globals.css
 *
 * Designers hand over `#RRGGBB` under `:root` / `[data-theme="dark"]`. The app ships
 * space-separated `r g b` triples under `:root` / `.dark`, because that form is what makes
 * Tailwind's `<alpha-value>` and bare `rgb(var(--x) / 0.4)` work — 542 alpha-modifier
 * utilities and 25 raw declarations depend on it. So a handoff can never be dropped in as
 * written, and hand-converting ~90 values twice (light + dark) is exactly the kind of
 * transcription a person gets wrong once in fifty.
 *
 * What this deliberately does NOT do:
 *
 *   - It never invents a value. A token the file does not define is LEFT ALONE and listed
 *     as untouched, loudly. Blanking a live token because a handoff omitted it is how the
 *     legacy HSL set (`--background-card`, `--input`, `--accent-warm`, …) and the wordmark
 *     tones would disappear from a theme swap without anyone noticing.
 *   - It never adds a token. A value with no `r g b` declaration in `globals.css` has no
 *     home; it is reported so a human decides where it belongs.
 *   - It does not touch the two mirrors. `lib/colors.ts` and `brand_colors.py` are not CSS
 *     and their field names differ, so it prints the exact old -> new list for each instead
 *     of guessing. `check-color-mirror.mjs` and `test_brand_colors.py` then fail until they
 *     are updated, which is the intended sequence, not an oversight.
 *
 * Rewriting is value-only: it substitutes inside existing declarations and never reorders,
 * reformats or drops the comments, which carry the measured L/C/hue rationale per slot.
 *
 * Exit 1 if the file cannot be parsed or nothing matched; 0 otherwise. stdlib only.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, relative, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const CSS = resolve(ROOT, "src/app/globals.css");

const args = process.argv.slice(2);
const WRITE = args.includes("--write");
const SOURCE = args.find((a) => !a.startsWith("--"));

if (!SOURCE) {
  console.error("usage: node scripts/import-design-tokens.mjs <tokens.css> [--write]");
  process.exit(1);
}

/** Selectors: designer form -> shipped form. */
const THEMES = [
  { mode: "light", from: ":root", to: ":root {" },
  { mode: "dark", from: '[data-theme="dark"]', to: ".dark {" },
];

const blockRange = (text, selector) => {
  const i = text.indexOf(selector);
  if (i < 0) return null;
  const open = text.indexOf("{", i);
  let depth = 0;
  for (let j = open; j < text.length; j++) {
    if (text[j] === "{") depth++;
    else if (text[j] === "}" && --depth === 0) return [open, j];
  }
  return null;
};

const toTriple = (hex) => {
  const s = hex.replace("#", "");
  const full =
    s.length === 3
      ? s
          .split("")
          .map((c) => c + c)
          .join("")
      : s;
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16)).join(" ");
};

// ── read the designer file ─────────────────────────────────────────────────────
const src = readFileSync(SOURCE, "utf8");
const designer = {};
for (const { mode, from } of THEMES) {
  const r = blockRange(src, from);
  if (!r) {
    console.error(
      `[import] could not find a \`${from}\` block in ${SOURCE}. A handoff must supply BOTH ` +
        `themes — a one-theme palette change has shipped twice in this codebase and both ` +
        `times it was reported as done (see docs/rules/palette-brief.md §7).`,
    );
    process.exit(1);
  }
  designer[mode] = {};
  for (const m of src.slice(r[0], r[1]).matchAll(/--([a-z0-9-]+):\s*(#[0-9A-Fa-f]{3,6})\s*;/g)) {
    designer[mode][m[1]] = m[2];
  }
}

// ── plan the substitution against the shipped file ─────────────────────────────
let css = readFileSync(CSS, "utf8");
const plan = {};
let matched = 0;

for (const { mode, to } of THEMES) {
  const r = blockRange(css, to);
  if (!r) {
    console.error(`[import] could not find a \`${to}\` block in ${relative(ROOT, CSS)}`);
    process.exit(1);
  }
  const block = css.slice(r[0], r[1]);
  const changed = [];
  const same = [];
  const untouched = [];

  const next = block.replace(
    /--([a-z0-9-]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g,
    (whole, name, a, b, c) => {
      const hex = designer[mode][name];
      const old = `${a} ${b} ${c}`;
      if (!hex) {
        untouched.push({ name, old });
        return whole;
      }
      const triple = toTriple(hex);
      if (triple === old) {
        same.push(name);
        return whole;
      }
      changed.push({ name, old, triple, hex });
      matched++;
      return `--${name}: ${triple};`;
    },
  );

  // designer values with nowhere to land
  const landed = new Set([...changed.map((x) => x.name), ...same]);
  const homeless = Object.keys(designer[mode]).filter(
    (n) => !landed.has(n) && !untouched.some((u) => u.name === n),
  );

  plan[mode] = { changed, same, untouched, homeless };
  if (WRITE) css = css.slice(0, r[0]) + next + css.slice(r[1]);
}

// ── report ─────────────────────────────────────────────────────────────────────
const P = (s = "") => console.log(s);
P(`[import] ${relative(process.cwd(), SOURCE)} -> ${relative(ROOT, CSS)}`);
P(`         hex -> "r g b"  ·  :root -> :root  ·  [data-theme="dark"] -> .dark`);

for (const { mode } of THEMES) {
  const { changed, same, untouched, homeless } = plan[mode];
  P("");
  P(
    `── ${mode.toUpperCase()} ──  ${changed.length} changed · ${same.length} already equal · ${untouched.length} untouched`,
  );
  for (const c of changed) {
    P(`   ${("--" + c.name).padEnd(22)} ${c.old.padEnd(13)} -> ${c.triple.padEnd(13)} (${c.hex})`);
  }
  if (untouched.length) {
    P("");
    P(`   LEFT ALONE — the handoff defines no value for these ${untouched.length} live token(s).`);
    P(`   They keep their current value. Confirm that is intended; do NOT blank them.`);
    for (const u of untouched) P(`     --${u.name.padEnd(20)} still ${u.old}`);
  }
  if (homeless.length) {
    P("");
    P(`   NO HOME — supplied by the handoff but has no \`r g b\` declaration in globals.css:`);
    for (const h of homeless) P(`     --${h.padEnd(20)} = ${designer[mode][h]}`);
    P(`   These need a human decision about where they belong (a token, a Tailwind key, or`);
    P(`   nothing). Several are derived in the app today, e.g. --c-skeleton-* and`);
    P(`   --scrollbar-* are computed from other tokens with alpha rather than set flat.`);
  }
}

// ── the two mirrors this script deliberately does not touch ────────────────────
const MIRROR_NOTE = [
  ["frontend/src/lib/colors.ts", "check-color-mirror.mjs"],
  ["backend/app/services/brand_colors.py", "backend/tests/test_brand_colors.py"],
];
P("");
P("── MIRRORS (not touched by this script) ──");
P("   The light palette is mirrored twice for surfaces that cannot read CSS variables.");
for (const [file, gate] of MIRROR_NOTE) P(`     ${file.padEnd(40)} guarded by ${gate}`);
const lightChanged = plan.light.changed;
if (lightChanged.length) {
  P("");
  P(`   ${lightChanged.length} light token(s) changed, so both mirrors need the same edit:`);
  for (const c of lightChanged) P(`     --${c.name.padEnd(20)} -> ${c.hex}`);
}
P("");
P("   Update them in the SAME commit. Both gates fail until you do — that is the design.");

if (!matched) {
  console.error(
    "\n[import] nothing matched. Either the handoff uses different token names than the " +
      "app, or the format assumption is wrong. Nothing was written.",
  );
  process.exit(1);
}

if (WRITE) {
  writeFileSync(CSS, css);
  P("");
  P(`[import] WROTE ${relative(ROOT, CSS)} — ${matched} value(s) substituted.`);
  P(`         Now run: npm run design:check   (expect the mirror gate to fail until the`);
  P(`         two files above are updated)`);
} else {
  P("");
  P("[import] report only — nothing written. Re-run with --write to apply.");
}
