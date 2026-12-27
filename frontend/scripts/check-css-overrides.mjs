#!/usr/bin/env node
/**
 * check-css-overrides — a CSS rule may not silently repaint a colour utility.
 *
 * `globals.css` contains rules whose selector names a Tailwind colour utility and then
 * sets that utility's own property to a DIFFERENT value. The browser resolves those on
 * specificity, so the class you read in the JSX is not the colour that renders.
 *
 * That is not hypothetical. `.dark .text-income { color: hsl(var(--accent-warm)) }`
 * meant dark income text rendered as the ACCENT — the two were byte-identical, OKLab
 * ΔE 0.0 — while `check-palette.mjs` measured `--c-income` and reported a healthy
 * separation. It also dropped ~30 sites below AA on income-soft grounds. A token-reading
 * gate is structurally blind to this: it measures what the tokens say, and an override
 * changes what the browser does.
 *
 * The class matters more than the instance. A palette is being redesigned; if the new
 * scheme is undermined by a rule like this, nothing else in the toolchain notices.
 *
 * TWO CHECKS
 *
 *   1. REPAINT — a rule names utility `X-name` and sets X's property to a value that
 *      resolves differently from `name`'s token. Reported per theme.
 *   2. PAIRED CONTRAST — when ONE selector names both a `bg-*` and a `text-*`, the
 *      ground and the foreground are both known from CSS alone, so the WCAG ratio is
 *      computable with no DOM. Reported when the override makes it WORSE than the
 *      un-overridden pair would have been.
 *
 * HONEST LIMITS — this does not compute the cascade.
 *
 *   - It cannot prove an override WINS. Specificity is approximable and Tailwind 3's
 *     layer order is a known constant, but `!important` and arbitrary variants make it
 *     an approximation. The trigger is "names a colour utility and paints something
 *     else", not "wins".
 *   - It cannot know what ground an element renders on, except in the paired case (2).
 *     The income defect was found by a person reasoning about a pill; this script would
 *     have caught the REPAINT but not the 4.26:1.
 *   - It cannot prove the BUILD honours `theme.textColor` — only that the config still declares
 *     it. The assertion below catches the declaration disappearing, which is the failure a
 *     Tailwind 4 migration produces; it would not catch a compiler that keeps the block and
 *     ignores it. Proving the rendered colour needs a real browser over rendered routes.
 *   - It is blind to overrides that do not NAME a utility. `.dark .settings-theme-scope
 *     input:not(…)` defeats every `text-*` on an input at specificity (0,8,1) and no
 *     selector-name match can see it. Those are printed as an ADVISORY — a review
 *     prompt, not a gate.
 *
 * Anything stronger needs a real browser over rendered routes. That is a different
 * tool, not a flag on this one.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = resolve(HERE, "../src/app/globals.css");
const TW = resolve(HERE, "../tailwind.config.js");

/**
 * Overrides that are deliberate. Each needs a reason naming what the rule is FOR and why
 * repainting the utility is the point rather than an accident. Same shape and same
 * discipline as the EXCEPTIONS list in check-palette.mjs: no blanket skips.
 */
const ALLOWED = {
  /* The two income entries that used to head this list are GONE, not renewed: the designer
     ruled that dark positives are her sage `--pos`, so `.dark .text-income` and the settings
     scope's warm `bg-income-soft` were deleted rather than re-argued. That also closes what
     this file's own header cites as the defect it was built for. Do not add them back without
     an answer from her. */
  ".dark .app-ground": {
    reason:
      "The curve is a data-URI SVG, which is a separate document: var() does not resolve inside " +
      "it, so the colour has to be baked into the encoded text once per theme. Her own answer of " +
      "12 September says so and gives all four values with their measured contrast against their " +
      "own ground — fill .045 in both themes (1.089 light, 1.086 dark) and the line 13% light, " +
      "12% dark (1.290 against 1.299; at 13% dark reads 1.334, visibly harder). The ink is the " +
      "existing theme ink, #241E16 and #DCD8CC — only the alpha belongs to this layer. There is no " +
      "transition on this property and the swap replaces the whole layer rather than a colour " +
      "inside it, so R10b is satisfied rather than skipped. check-grond.mjs pins all four values.",
  },
  ".dark .bg-white": { reason: "Retrofit: literal bg-white on dark becomes the card ground." },
  ".dark .bg-neutral-100": { reason: "Retrofit: stray Tailwind default mapped onto the theme." },
  ".dark .bg-neutral-300": { reason: "Retrofit: stray Tailwind default mapped onto the theme." },
  ".dark .bg-slate-900": { reason: "Retrofit: stray Tailwind default mapped onto the theme." },
  ".dark .border-slate-700": { reason: "Retrofit: stray Tailwind default mapped onto the theme." },
  ".dark .hover\\:bg-white": {
    reason: "Retrofit: literal bg-white on dark becomes the input ground.",
  },
  ".dark .text-white": {
    reason:
      "A white label on a saturated dark FILL is repainted to the base ink, which is a genuine " +
      "repair (bg-accent 3.25:1 -> 5.86:1, bg-warn 1.65:1 -> 11.53:1). `bg-danger` is " +
      "deliberately excluded from that rule — its dark fill is quiet by design, so it is the " +
      "one fill in the set that needs a LIGHT label.",
  },
};

// ── read the tokens ────────────────────────────────────────────────────────────────
const rawCss = readFileSync(CSS, "utf8");

/** Strip comments, preserving line numbers so every finding can cite one. */
const css = rawCss.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));

const blockOf = (selector) => {
  const i = css.indexOf(selector);
  if (i < 0) return "";
  const open = css.indexOf("{", i);
  let depth = 0;
  for (let j = open; j < css.length; j++) {
    if (css[j] === "{") depth++;
    else if (css[j] === "}" && --depth === 0) return css.slice(open, j);
  }
  return "";
};

const readVars = (selector) => {
  const out = {};
  for (const m of blockOf(selector).matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) {
    out[m[1]] = m[2].trim();
  }
  return out;
};

const THEMES = [
  { mode: "light", vars: readVars(":root {") },
  { mode: "dark", vars: readVars(".dark {") },
];

// ── colour resolution ──────────────────────────────────────────────────────────────
const hslToRgb = (h, s, l) => {
  s /= 100;
  l /= 100;
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;
  const [r, g, b] =
    h < 60
      ? [c, x, 0]
      : h < 120
        ? [x, c, 0]
        : h < 180
          ? [0, c, x]
          : h < 240
            ? [0, x, c]
            : h < 300
              ? [x, 0, c]
              : [c, 0, x];
  return [r, g, b].map((v) => Math.round((v + m) * 255));
};

/** Resolve a CSS colour expression to [r,g,b], following one level of var(). */
const resolveColor = (expr, vars, depth = 0) => {
  if (!expr || depth > 4) return null;
  const value = expr.trim();

  const varRef = value.match(/^(rgb|hsl)\(\s*var\(\s*--([a-z0-9-]+)\s*\)/);
  if (varRef) {
    const inner = vars[varRef[2]];
    if (!inner) return null;
    return resolveColor(`${varRef[1]}(${inner})`, vars, depth + 1);
  }

  const bare = value.match(/^var\(\s*--([a-z0-9-]+)\s*\)$/);
  if (bare) return resolveColor(vars[bare[1]], vars, depth + 1);

  const triple = value.match(/^(\d+)\s+(\d+)\s+(\d+)$/);
  if (triple) return [1, 2, 3].map((i) => Number(triple[i]));

  const rgb = value.match(/^rgb\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/);
  if (rgb) return [1, 2, 3].map((i) => Number(rgb[i]));

  const hslTriple = value.match(/^(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%$/);
  if (hslTriple) return hslToRgb(Number(hslTriple[1]), Number(hslTriple[2]), Number(hslTriple[3]));

  const hsl = value.match(/^hsl\(\s*(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%/);
  if (hsl) return hslToRgb(Number(hsl[1]), Number(hsl[2]), Number(hsl[3]));

  const hex = value.match(/^#([0-9a-f]{6})\b/i);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16));

  return null;
};

const s2lin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const luminance = ([r, g, b]) => {
  const [R, G, B] = [r, g, b].map((v) => s2lin(v / 255));
  return 0.2126 * R + 0.7152 * G + 0.0722 * B;
};
const contrast = (a, b) => {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
const hex = ([r, g, b]) =>
  `#${[r, g, b].map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("")}`;

// ── what each Tailwind colour utility resolves to ──────────────────────────────────
const tw = readFileSync(TW, "utf8");

const sectionOf = (key) => {
  const i = tw.indexOf(`${key}: {`);
  if (i < 0) return "";
  const open = tw.indexOf("{", i);
  let depth = 0;
  for (let j = open; j < tw.length; j++) {
    if (tw[j] === "{") depth++;
    else if (tw[j] === "}" && --depth === 0) return tw.slice(open, j);
  }
  return "";
};

/** name -> css var, from the `colors` block (fills) and `textColor` (text role). */
const parseNames = (block) => {
  const out = {};
  for (const m of block.matchAll(
    /["']?([a-z][a-z0-9-]*)["']?:\s*["']rgb\(var\(--([a-z0-9-]+)\)/g,
  )) {
    out[m[1]] = m[2];
  }
  return out;
};

const FILL_TOKENS = parseNames(sectionOf("colors"));
const TEXT_ROLE_TOKENS = parseNames(sectionOf("textColor"));
const TEXT_TOKENS = { ...FILL_TOKENS, ...TEXT_ROLE_TOKENS };

/**
 * THE PREMISE THIS GATE RESTS ON, ASSERTED RATHER THAN ASSUMED.
 *
 * Every check below compares a CSS rule against the value it BELIEVES a utility has, and that
 * belief comes from the same file the belief is about. So the one thing this script cannot notice
 * is its own expectation moving: if the `textColor` block stops being honoured, `text-income`
 * quietly resolves to the FILL token instead, the comparisons are made against that, and the
 * script reports that nothing is repainted.
 *
 * That is not a worry, it is a measurement: removing the block from the config leaves this
 * script's output byte-identical to a clean run, exit 0, "no colour utility is silently
 * repainted". A Tailwind 4 migration does exactly that removal — v4 has no per-utility colour
 * namespace, so `theme.textColor` lands in an inert namespace and generates nothing.
 *
 * `textColor` has exactly one reader in the whole toolchain, and it is this line. No other gate
 * mentions it, and none mentions `--c-income-text`. So the assertion belongs here or nowhere.
 */
const DIVERGENT = Object.keys(TEXT_ROLE_TOKENS).filter(
  (name) => TEXT_ROLE_TOKENS[name] !== FILL_TOKENS[name],
);
if (DIVERGENT.length === 0) {
  console.error(
    "[css-overrides] the `textColor` block declares no token that differs from `colors`.\n" +
      "  Either it was removed, or a build no longer honours it. Either way the rule that\n" +
      "  `text-income` is not `bg-income` (ADR-0017) has stopped being expressed, and every\n" +
      "  check below would silently re-aim at the fill tokens and pass.\n" +
      "  Restore the block, or retire this gate deliberately with the rule it guards.",
  );
  process.exit(1);
}

/** Which CSS property a utility prefix owns. */
const PREFIX = {
  text: { props: ["color", "-webkit-text-fill-color"], tokens: () => TEXT_TOKENS },
  bg: { props: ["background-color", "background"], tokens: () => FILL_TOKENS },
  border: {
    props: [
      "border-color",
      "border",
      "border-top-color",
      "border-bottom-color",
      "border-left-color",
      "border-right-color",
    ],
    tokens: () => FILL_TOKENS,
  },
  fill: { props: ["fill"], tokens: () => FILL_TOKENS },
  stroke: { props: ["stroke"], tokens: () => FILL_TOKENS },
};

// ── walk the rules ─────────────────────────────────────────────────────────────────
const lineOf = (index) => css.slice(0, index).split("\n").length;

const rules = [];
{
  let i = 0;
  while (i < css.length) {
    const open = css.indexOf("{", i);
    if (open < 0) break;
    let depth = 0;
    let close = open;
    for (let j = open; j < css.length; j++) {
      if (css[j] === "{") depth++;
      else if (css[j] === "}" && --depth === 0) {
        close = j;
        break;
      }
    }
    const body = css.slice(open + 1, close);
    // Nested blocks (@layer, @media) are containers, not rules — descend instead.
    if (/\{/.test(body)) {
      i = open + 1;
      continue;
    }
    const selector = css.slice(css.lastIndexOf("}", open - 1) + 1, open).trim();
    if (selector && !selector.startsWith("@")) {
      rules.push({ selector, body, line: lineOf(open) });
    }
    i = close + 1;
  }
}

const findings = [];
const advisories = [];

/**
 * Comments are stripped first. `(?:^|;)` anchoring alone misses any declaration
 * preceded by a comment, and that is not hypothetical: the hardcoded dark body glow
 * sat directly under its own explanatory comment, so this returned null for it and
 * the rule was never even advised.
 */
const declOf = (body, prop) => {
  const clean = body.replace(/\/\*[\s\S]*?\*\//g, " ");
  const m = clean.match(new RegExp(`(?:^|;|\\s)${prop}\\s*:\\s*([^;]+)`, "i"));
  return m ? m[1].trim() : null;
};

/**
 * Every property that can put paint on screen. `background-image` is the one that
 * mattered: a radial-gradient carrying a literal cognac brown re-tinted the whole
 * dark theme, and because only `color` / `background-color` / `border-color` were
 * inspected, the check reported the ADJACENT token-based rule and stayed silent
 * about the offender.
 */
const PAINT_PROPS = [
  "color",
  "background-color",
  "background-image",
  "background",
  "border-color",
  "box-shadow",
  "outline-color",
  "fill",
  "stroke",
  "text-decoration-color",
  "caret-color",
];

/**
 * Specificity of the strongest comma-branch, as (classes+attrs+pseudo-classes)*100 +
 * elements. A bare utility is one class = 100, so anything ABOVE 100 can silently
 * beat it. The previous test counted `[.[:]` characters and required >= 2, which
 * scores `.dark body` as 1 and skipped it — the exact selector that broke the theme.
 */
const specificity = (selector) =>
  selector
    .split(",")
    .map((s) => {
      const b = (s.match(/\.[a-zA-Z_-][\w-]*|\[[^\]]+\]|:(?!:)[a-z-]+/g) ?? []).length;
      const c = (s.match(/(?:^|[\s>+~])[a-z][a-z0-9]*\b(?![\w-]*\()/gi) ?? []).length;
      return b * 100 + c;
    })
    .reduce((max, x) => Math.max(max, x), 0);

/**
 * Does this rule paint a literal colour with a HUE, after token references are
 * removed? That is the split that decides fail-vs-advise.
 *
 * A chromatic literal cannot be reached by a palette swap, so it survives one and
 * re-tints the theme — the failure this gate now exists to prevent. An achromatic
 * one (black/white/grey, at any alpha) cannot: `#fff` for paper in a print rule and
 * `rgb(0 0 0 / .45)` in a shadow mean the same thing in every palette. Measured over
 * the shipped CSS the split is 1 chromatic against 8 achromatic, so failing on
 * chromatic only is a real assertion rather than a wall of noise.
 */
const chromaticLiteral = (decls) => {
  const stripped = decls
    .join(" ; ")
    .replace(/rgb\(\s*var\([^)]*\)[^)]*\)/gi, "")
    .replace(/var\(--[a-z0-9-]+[^)]*\)/gi, "");
  for (const m of stripped.matchAll(
    /#([0-9a-f]{3,8})\b|rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/gi,
  )) {
    let ch;
    if (m[1]) {
      const h =
        m[1].length === 3
          ? m[1]
              .split("")
              .map((x) => x + x)
              .join("")
          : m[1].slice(0, 6);
      ch = [0, 2, 4].map((k) => parseInt(h.slice(k, k + 2), 16));
    } else {
      ch = [m[2], m[3], m[4]].map(Number);
    }
    if (!(ch[0] === ch[1] && ch[1] === ch[2])) return m[0];
  }
  return null;
};

/** Is this rule allow-listed? Matched on the longest allow-key its selector contains. */
const allowanceFor = (selector) =>
  Object.entries(ALLOWED)
    .filter(([key]) => selector.includes(key))
    .sort((a, b) => b[0].length - a[0].length)[0];

for (const rule of rules) {
  const named = [
    ...rule.selector.matchAll(/\.((?:text|bg|border|fill|stroke))-([a-z][a-z0-9-]*)/g),
  ];
  if (named.length === 0) {
    // A rule that paints at a specificity able to beat a utility, without naming one.
    // Split by whether the paint can survive a palette swap: a chromatic literal is a
    // FINDING (it re-tints the theme silently); anything token-based or achromatic is
    // an advisory.
    const decls = PAINT_PROPS.map((p) => declOf(rule.body, p)).filter(Boolean);
    if (decls.length && specificity(rule.selector) > 100) {
      const literal = chromaticLiteral(decls);
      const where = `${rule.line}: ${rule.selector.replace(/\s+/g, " ").slice(0, 90)}`;
      /* THIS BRANCH HAD NO ESCAPE HATCH, while the message it prints tells the reader to add an
         ALLOWED entry. A rule that paints a literal without naming a utility could therefore only
         be silenced by changing the paint — which is the wrong answer when the paint is literal
         BECAUSE IT HAS TO BE: a data-URI SVG is a separate document and `var()` does not resolve
         inside it. Found on `.dark .app-ground`, 12 September 2026; the allow-list is consulted
         here now, exactly as it is on the named-utility path below. */
      if (literal && allowanceFor(rule.selector)) continue;
      if (literal) {
        findings.push(
          `${where}\n        paints the literal colour ${literal}, outside the token system, at a ` +
            `specificity that beats a utility.\n        A palette swap cannot reach it, so it ` +
            `survives one and re-tints the theme: this is exactly how a hardcoded cognac glow\n` +
            `        left a warm cast over the cool Middernacht base. Move it onto a token ` +
            `(--body-gradient-1/2 exists for\n        page washes), or if it is genuinely ` +
            `palette-independent make it achromatic.`,
        );
      } else {
        advisories.push(where);
      }
    }
    continue;
  }

  const allowance = allowanceFor(rule.selector);
  // A `.dark`-scoped rule only applies in the dark theme. Without this the same rule is
  // reported twice, once against light values it can never reach.
  const scoped = /(^|\s)\.dark(\s|\.)/.test(rule.selector)
    ? THEMES.filter((t) => t.mode === "dark")
    : THEMES;

  for (const [, prefix, name] of named) {
    const spec = PREFIX[prefix];
    const token = spec.tokens()[name];
    if (!token) continue; // not a themed utility (bg-white, text-xs, …)

    const painted = spec.props.map((p) => declOf(rule.body, p)).find(Boolean);
    if (!painted) continue;

    for (const theme of scoped) {
      const want = resolveColor(`rgb(${theme.vars[token]})`, theme.vars);
      const got = resolveColor(painted, theme.vars);
      if (!want || !got) continue;
      if (want.every((v, k) => v === got[k])) continue;

      if (allowance) continue;
      findings.push(
        `${theme.mode} ${CSS.split("/").pop()}:${rule.line} — \`${rule.selector.replace(/\s+/g, " ")}\` ` +
          `repaints \`${prefix}-${name}\` from ${hex(want)} (--${token}) to ${hex(got)}` +
          (/\/\s*[\d.]+\s*\)/.test(painted) ? " at partial alpha (composite differs)" : "") +
          `. ` +
          `The class in the JSX is not the colour that renders, and no token-reading check can see it.`,
      );
    }
  }

  // Paired: one selector names both a ground and a foreground, so contrast is computable.
  const bg = named.find(([, p]) => p === "bg");
  const fg = named.find(([, p]) => p === "text");
  if (!bg || !fg) continue;
  for (const theme of scoped) {
    const ground = resolveColor(`rgb(${theme.vars[FILL_TOKENS[bg[2]]]})`, theme.vars);
    if (!ground) continue;
    const before = resolveColor(`rgb(${theme.vars[TEXT_TOKENS[fg[2]]] ?? ""})`, theme.vars);
    const after = resolveColor(declOf(rule.body, "color") ?? "", theme.vars);
    if (!after) continue;
    const now = contrast(after, ground);
    if (now >= 4.5) continue;
    const was = before ? contrast(before, ground) : null;
    if (was !== null && now >= was) continue;
    findings.push(
      `${theme.mode} ${CSS.split("/").pop()}:${rule.line} — \`${rule.selector.replace(/\s+/g, " ")}\` ` +
        `repaints the label to ${hex(after)} on ${hex(ground)}: ${now.toFixed(2)}:1` +
        (was ? `, where the un-overridden ${hex(before)} gives ${was.toFixed(2)}:1` : "") +
        `. The override CREATES the failure.`,
    );
  }
}

if (findings.length) {
  console.error(`[css-overrides] ${findings.length} rule(s) repaint a colour utility:`);
  for (const f of findings) console.error(`  - ${f}`);
  console.error(
    "\nFix: stop repainting the utility, or scope the override so it cannot reach the case that " +
      "breaks.\nA deliberate one needs an ALLOWED entry in scripts/check-css-overrides.mjs with a " +
      "reason\nnaming what the rule is FOR — not a blanket skip.",
  );
  process.exit(1);
}

console.log("[css-overrides] no colour utility is silently repainted");
for (const [key, { reason }] of Object.entries(ALLOWED)) {
  if (reason.length > 120) console.log(`  ACCEPTED · ${key}\n      ${reason}`);
}
if (advisories.length) {
  console.log(
    `\n  ADVISORY — ${advisories.length} rule(s) paint a colour at specificity >= 2 without naming a\n` +
      "  utility, so this check is structurally blind to them. Review, not a gate:",
  );
  for (const a of advisories.slice(0, 12)) console.log(`    ${a}`);
  if (advisories.length > 12) console.log(`    … and ${advisories.length - 12} more`);
}
