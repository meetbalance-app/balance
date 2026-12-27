#!/usr/bin/env node
/**
 * check-color-mirror — `lib/colors.ts` must agree with the shipped CSS tokens.
 *
 * `globals.css` is the source of truth for colour, but SVG/Recharts/canvas fills cannot
 * follow CSS custom properties reliably, so `src/lib/colors.ts` carries a second,
 * hand-maintained copy as literal hexes. Every chart, donut, waterfall, budget bar,
 * heat ribbon, category dot and the PDF finisher reads from THAT copy.
 *
 * Nothing tied the two together. The backend mirror is gated — `tests/test_brand_colors.py`
 * parses the CSS and fails the build when `brand_colors.py` drifts — and the categorical
 * chain is gated too: `tests/test_category_palette.py` pins `CAT_TONES` / `NEUTRAL` /
 * `SEMANTIC` to this file. But the link from the CSS to this file was missing, which made
 * the whole chain rest on an unchecked hop:
 *
 *     globals.css  --(UNCHECKED)-->  lib/colors.ts  --(gated)-->  category_palette.py
 *     globals.css  --(gated)------->  brand_colors.py
 *
 * The consequence is specific and silent: a palette change updates the CSS, re-themes all
 * the chrome, passes every gate — and leaves every chart on the old palette. No test fails,
 * nothing looks broken in isolation, and the two halves of a dashboard disagree. This gate
 * closes that hop, which also makes `category_palette.py` transitively pinned to the CSS.
 *
 * Both themes are checked. A one-theme mirror gate would repeat the mistake ADR-0017
 * records twice over: the danger split shipped light-only, the income fix nearly shipped
 * dark-only.
 *
 * Fields with no token get an explicit DERIVED entry stating what they are derived from.
 * A field in NEITHER list is a finding — so adding a colour to the palette cannot silently
 * escape the mirror, which is how the drift this gate exists for started.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = resolve(HERE, "../src/app/globals.css");
const TS = resolve(HERE, "../src/lib/colors.ts");

/** RawPalette field -> the CSS custom property (without `--`) it mirrors. */
const MIRRORED = {
  bgBase: "c-bg-base",
  surface: "c-bg-surface",
  statusbar: "c-statusbar",
  income: "c-income",
  income3: "c-income-3",
  expense: "c-expense",
  transfer: "c-transfer",
  accent: "c-accent",
  warn: "c-warn",
  danger: "c-danger",
  muted: "c-text-muted",
  subtle: "c-text-subtle",
  border: "c-border",
  borderStrong: "c-border-strong",
  borderSoft: "c-border-soft",
  textPrimary: "c-text-primary",
  textSecondary: "c-text-secondary",
  brandInk: "c-brand-ink",
  brandCream: "c-brand-cream",
  // The PDF wordmark's dot takes --c-brand-dot, the same token the app's own <BrandMark/>
  // uses. It used to follow the theme accent, which was invisible for as long as the accent
  // happened to be a tan-adjacent sage: the two surfaces already disagreed (#556b57 on paper
  // against #b1a07f on screen) and nobody could see it. v4.0 makes the accent ink, so the
  // same link would print a near-black dot — the wordmark is brand, not interaction.
  logoDot: "c-brand-dot",
  categoricalNeutral: "c-neutral",
  budOk: "bud-ok",
  budNear: "bud-near",
};

/**
 * Fields that deliberately have NO token, each with what it derives from. These are
 * lighter/bolder steps and alpha ticks that exist only on raster/vector surfaces, so the
 * CSS never needs them. Listed rather than skipped: the point is that the set is
 * countable and every entry had to be argued for.
 */
const DERIVED = {
  incomeSoftBright:
    "a lighter step off `income`, needed because the income family has four members and " +
    "only three textures (see category_palette.py SEMANTIC). No CSS surface uses it.",
  expenseSoftBright: "the same lighter step for `expense`. Chart-only.",
  warnStrong: "a brighter `warn` for chart marks that must read against a dark fill. Chart-only.",
  axisTick:
    "an ALPHA tick colour (`rgb(... / 0.85)`), not a flat token — it composites over " +
    "whatever the chart surface is. Derived from --c-text-subtle.",
};

/**
 * Positional arrays: each mirrors a numbered token family in order. Same reasoning as the
 * scalar map — an array that escapes the mirror drifts silently, and for the heat ramp that
 * is invisible rather than wrong-looking (five plausible greens in the wrong order still
 * read as a heatmap).
 */
const POSITIONAL = {
  categorical: {
    prefix: "c",
    why:
      "The ladder order IS the ladder (ADR-0017) — category colours are stored " +
      "theme-agnostically by SLOT, so a drift repaints existing rows rather than adding a " +
      "new colour.",
  },
  heat: {
    prefix: "h",
    why:
      "The spend heat ramp is delivered as measured steps. It was previously a generated " +
      "alpha scale over the accent, which is exactly the drift this gate exists for: the " +
      "chrome would re-theme and the heatmap would not.",
  },
};

/**
 * Recorded divergences. Empty, and that is the point: `dark:subtle` lived here since the
 * chart-surface audit, and v4.0 closed it by re-stepping --c-text-subtle warm and mirroring
 * colors.ts to it. Keep this list short — one divergence against ~44 assertions is a gate with
 * a documented edge; five would be a gate that mostly says yes.
 */
const EXCEPTIONS = {};

// ── read the shipped tokens ────────────────────────────────────────────────────
const css = readFileSync(CSS, "utf8");
const blockOf = (text, selector) => {
  const i = text.indexOf(selector);
  if (i < 0) return "";
  const open = text.indexOf("{", i);
  let depth = 0;
  for (let j = open; j < text.length; j++) {
    if (text[j] === "{") depth++;
    else if (text[j] === "}" && --depth === 0) return text.slice(open, j);
  }
  return "";
};
const hex = (r, g, b) =>
  "#" + [r, g, b].map((v) => Number(v).toString(16).padStart(2, "0")).join("");
const cssTokens = (selector) => {
  const block = blockOf(css, selector);
  const out = {};
  for (const m of block.matchAll(
    /--(c[0-9]+|h[0-9]+|c-[a-z0-9-]+|bud-[a-z]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g,
  )) {
    out[m[1]] = hex(m[2], m[3], m[4]);
  }
  return out;
};

// ── read the TypeScript mirror ─────────────────────────────────────────────────
const ts = readFileSync(TS, "utf8");
/** The `const NAME: RawPalette = { … };` object literal, brace-matched. */
const paletteLiteral = (name) => {
  const m = ts.match(new RegExp(`const\\s+${name}\\s*:\\s*RawPalette\\s*=\\s*\\{`));
  if (!m) return null;
  const open = ts.indexOf("{", m.index);
  let depth = 0;
  for (let j = open; j < ts.length; j++) {
    if (ts[j] === "{" || ts[j] === "[") depth++;
    else if (ts[j] === "}" || ts[j] === "]") {
      if (--depth === 0) return ts.slice(open + 1, j);
    }
  }
  return null;
};
const tsPalette = (name) => {
  const body = paletteLiteral(name);
  if (body == null) return null;
  const out = {};
  // scalar string fields
  for (const m of body.matchAll(/^\s*([A-Za-z][A-Za-z0-9]*)\s*:\s*"([^"]+)"\s*,/gm)) {
    out[m[1]] = m[2];
  }
  // the positional arrays
  for (const field of Object.keys(POSITIONAL)) {
    const arr = body.match(new RegExp(`${field}\\s*:\\s*\\[([\\s\\S]*?)\\]`));
    if (arr) out[field] = [...arr[1].matchAll(/"(#[0-9a-fA-F]{3,8})"/g)].map((x) => x[1]);
  }
  return out;
};

/** Every field declared on the RawPalette interface — the completeness check's spine. */
const interfaceFields = () => {
  const m = ts.match(/interface\s+RawPalette\s*\{([\s\S]*?)\n\}/);
  if (!m) return [];
  return [...m[1].matchAll(/^\s*([A-Za-z][A-Za-z0-9]*)\s*[?]?\s*:/gm)].map((x) => x[1]);
};

const THEMES = [
  { mode: "light", selector: ":root {", tsName: "LIGHT" },
  { mode: "dark", selector: ".dark {", tsName: "DARK" },
];

const findings = [];
const notes = [];

// ── every field is either mirrored or explicitly derived ───────────────────────
const fields = interfaceFields();
if (!fields.length) {
  findings.push(`could not parse the RawPalette interface from ${TS}`);
}
for (const f of fields) {
  if (POSITIONAL[f]) continue;
  if (MIRRORED[f] || DERIVED[f]) continue;
  findings.push(
    `RawPalette.${f} is neither mirrored to a CSS token nor listed as DERIVED. Add it to ` +
      `MIRRORED with its token, or to DERIVED with what it derives from — an unlisted ` +
      `colour is exactly the drift this gate exists to stop.`,
  );
}
for (const f of Object.keys(MIRRORED)) {
  if (!fields.includes(f)) {
    findings.push(
      `MIRRORED names RawPalette.${f}, which no longer exists in ${TS}. Remove the entry ` +
        `so the map cannot quietly claim coverage it does not have.`,
    );
  }
}

// ── the values agree, per theme ────────────────────────────────────────────────
for (const { mode, selector, tsName } of THEMES) {
  const tokens = cssTokens(selector);
  const palette = tsPalette(tsName);
  if (!palette) {
    findings.push(`${mode}: could not parse the ${tsName} RawPalette literal from ${TS}`);
    continue;
  }
  if (!Object.keys(tokens).length) {
    findings.push(`${mode}: could not read any --c-* token from ${CSS} block ${selector}`);
    continue;
  }

  let checked = 0;
  for (const [field, token] of Object.entries(MIRRORED)) {
    const want = tokens[token];
    const got = palette[field];
    if (want == null) {
      findings.push(
        `${mode}: --${token} is missing from ${selector.trim()} but RawPalette.${field} ` +
          `mirrors it. Either the token was renamed (update MIRRORED) or it was dropped ` +
          `(then ${field} has no source of truth).`,
      );
      continue;
    }
    if (got == null) {
      findings.push(`${mode}: ${tsName}.${field} is missing — it must mirror --${token} (${want})`);
      continue;
    }
    checked++;
    if (got.toLowerCase() !== want.toLowerCase()) {
      const e = EXCEPTIONS[`${mode}:${field}`];
      // An exception only covers the EXACT pair it was argued for. If either side moves,
      // the reasoning no longer applies and the gate fails again — which is the point.
      if (
        e &&
        e.expected.toLowerCase() === want.toLowerCase() &&
        e.actual.toLowerCase() === got.toLowerCase()
      ) {
        notes.push(
          `${mode} · ${field}: RECORDED DIVERGENCE — colors.ts ${got} vs --${token} ${want}\n` +
            `      ${e.reason}`,
        );
        continue;
      }
      findings.push(
        `${mode}: ${tsName}.${field} is ${got} but --${token} is ${want}. Charts and the ` +
          `PDF surface would render the stale value while the chrome renders the token.` +
          (e
            ? `\n        NOTE: a divergence was recorded for ${mode}:${field}, but for ` +
              `${e.actual} vs ${e.expected}. One side has moved since, so the recorded ` +
              `reasoning no longer covers this pair — re-argue it or fix it.`
            : ""),
      );
    }
  }

  // the positional token families
  let slots = 0;
  for (const [field, { prefix, why }] of Object.entries(POSITIONAL)) {
    const mine = palette[field] ?? [];
    const theirs = [];
    for (let i = 1; ; i++) {
      const v = tokens[`${prefix}${i}`];
      if (!v) break;
      theirs.push(v);
    }
    if (mine.length !== theirs.length) {
      findings.push(
        `${mode}: ${tsName}.${field} has ${mine.length} step(s) but the CSS ships ` +
          `${theirs.length} (--${prefix}1..--${prefix}${theirs.length}). ${why}`,
      );
    }
    for (let i = 0; i < Math.min(mine.length, theirs.length); i++) {
      if (mine[i].toLowerCase() !== theirs[i].toLowerCase()) {
        findings.push(
          `${mode}: ${tsName}.${field}[${i}] is ${mine[i]} but --${prefix}${i + 1} is ` +
            `${theirs[i]}. ${why}`,
        );
      }
    }
    slots += Math.min(mine.length, theirs.length);
  }
  notes.push(
    `${mode}: ${checked} mirrored field(s) + ${slots} positional slot(s) agree with ` +
      `${selector.trim()}`,
  );
}

notes.push(
  `${Object.keys(DERIVED).length} field(s) deliberately have no token: ` +
    Object.keys(DERIVED).join(", "),
);
notes.push(
  "chain now closed: globals.css -> lib/colors.ts (this gate) -> category_palette.py " +
    "(backend/tests/test_category_palette.py); globals.css -> brand_colors.py " +
    "(backend/tests/test_brand_colors.py)",
);

if (findings.length) {
  console.error(`[color-mirror] ${findings.length} drift(s) between the CSS and lib/colors.ts:`);
  for (const f of findings) console.error(`  - ${f}`);
  console.error(
    `\nFix: update src/lib/colors.ts to the shipped token values in the SAME commit as the\n` +
      `CSS change. Charts, canvas and the PDF finisher read colors.ts, not the tokens.`,
  );
  process.exit(1);
}
console.log("[color-mirror] lib/colors.ts agrees with the shipped tokens in both themes");
console.log(
  "  NIET GEDEKT: this compares two DECLARATIONS. A colour that reaches the screen through a\n" +
    "  third path — an inline style, a chart library default, a canvas fill — is invisible here,\n" +
    "  and so is whether the agreed value is the value she asked for.",
);
for (const n of notes) console.log(`  ${n}`);
