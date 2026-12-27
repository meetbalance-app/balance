#!/usr/bin/env node
/**
 * check-palette — the categorical palette must stay separable (ADR-0017).
 *
 * Reads the SHIPPED tokens straight out of src/app/globals.css (--c1..--cN and the
 * surfaces) so it can never validate a stale copy, and runs the computable colour
 * checks on each theme:
 *
 *   1. Lightness band      OKLCH L inside the mode's band
 *   2. Chroma floor        OKLCH C >= 0.10
 *   3. CVD separation      OKLab dE (x100) between adjacent slots under simulated
 *                          protanopia/deuteranopia (Machado-Oliveira-Fernandes 2009,
 *                          severity 1.0). Target 8.
 *   4. Normal-vision floor Worst adjacent pair under unsimulated vision. Floor 15.
 *   5. Contrast vs surface WCAG ratio of each slot against its chart surface.
 *   6. Slot cap            No more than MAX_SLOTS; the tail groups as "Other".
 *
 * Checks 3, 4 and 6 are what stop the palette silently collapsing again: before
 * ADR-0017 every slot sat within L 0.61-0.72 and the worst adjacent pair was
 * dE 4.8 to NORMAL vision, with two slots printing as the identical grey.
 *
 * Deviations live in EXCEPTIONS below, each with its reason inline. An exception
 * downgrades one check for one theme to a printed note; everything else still
 * fails the run. There is deliberately no blanket "skip" — a permanently red gate
 * is one people learn to ignore.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = resolve(HERE, "../src/app/globals.css");
const TEXTURE_SRC = resolve(HERE, "../src/components/charts/category-texture.tsx");

/**
 * Effective tone coverage per texture, DERIVED from the geometry the component
 * actually emits — not a second copy of the numbers.
 *
 * A pattern is part tone and part ground, so a textured mark renders as
 * `mix(tone, ground, coverage)`. Reading the primitives out of the component means a
 * change to the tile, stroke or alpha re-measures here instead of silently
 * invalidating this check.
 */
const COVERAGE = (() => {
  const src = readFileSync(TEXTURE_SRC, "utf8");
  const num = (name) => {
    const m = src.match(new RegExp(`const ${name}\\s*=\\s*([0-9.]+)\\s*;`));
    if (!m) throw new Error(`check-palette: cannot read ${name} from ${TEXTURE_SRC}`);
    return Number(m[1]);
  };
  const tile = num("TILE");
  const hatchInk = num("HATCH_STROKE") / tile;
  const stippleInk = (Math.PI * num("STIPPLE_RADIUS") ** 2) / tile ** 2;
  return {
    solid: 1,
    hatch: hatchInk + (1 - hatchInk) * num("HATCH_BASE_ALPHA"),
    stipple: stippleInk + (1 - stippleInk) * num("STIPPLE_BASE_ALPHA"),
  };
})();

const MAX_SLOTS = 4;

/**
 * Semantic pairs that carry meaning, asserted in BOTH themes.
 *
 * This exists because a real defect shipped: dark `danger` sat ΔE 5.9 from dark
 * `expense`, so in Cognac Noir an error still rendered as an ordinary outgoing
 * amount — the exact bug the light split had fixed. Dark was assumed to follow
 * light. A gate that checks one theme is not a gate.
 *
 * `income`/`expense` is deliberately absent as a DISTANCE check: they are a
 * red/green pair by design (ΔE ~2.4 under CVD) and the protection is the sign
 * glyph. That is asserted structurally below instead.
 */
const SEMANTIC_PAIRS = [
  { a: "c-expense", b: "c-danger", min: 10, why: "an error must not read as an ordinary expense" },
  // The TEXT role sits closer to expense than the fill does (ΔE ~7 in dark vs 18.7),
  // and that is accepted: error text and expense amounts never share visual space,
  // and the row-level distinction this whole split exists to protect lives on the
  // FILL, which is gated above at 10. Gated anyway so the 7 cannot quietly erode.
  {
    a: "c-expense",
    b: "c-danger-text",
    min: 6,
    why: "error text must stay distinguishable from an expense amount",
  },
  { a: "c-income", b: "c-warn", min: 6, why: "a warning must not read as income" },
  { a: "c-expense", b: "c-warn", min: 6, why: "a warning must not read as an expense" },
];

/** income/expense are intentionally close — assert the sign gate still guards them. */
const SIGN_GATE = "scripts/check-amount-sign.mjs";
const BAND = { light: [0.43, 0.77], dark: [0.48, 0.67] };
const CHROMA_FLOOR = 0.1;
const CVD_TARGET = 8.0;
const NORMAL_FLOOR = 15.0;
const CONTRAST_MIN = 3.0;

/**
 * The seven grounds, and the fills measured against them.
 *
 * This gate used to read ONE ground — `--c-bg-surface`, and its own output said so ("the most
 * generous ground"). The rule it was enforcing has required seven plus the token's own `-soft`
 * since v3.2, and the semantic fills were not measured against ANY ground: the single
 * measurement covered the categorical ladder only, as a printed note rather than an assertion.
 * So the one class of colour that actually carries the 3:1 non-text bar — badges, pills, bars,
 * icon strokes — had no gate at all.
 */
const GROUND_TOKENS = [
  "c-bg-surface",
  "c-bg-tint",
  "c-bg-base",
  "c-bg-elevated",
  "c-bg-segment",
  "c-accent-soft",
  "c-bg-overlay",
];

/** Semantic colours used as FILLS. The categorical ladder is scoped to its label instead. */
const FILL_TOKENS = [
  "c-income",
  "c-expense",
  "c-transfer",
  "c-accent",
  "c-violet",
  "c-sky",
  "c-warn",
  "c-danger",
  "bud-ok",
  "bud-near",
];

/**
 * The CLOSED list of grounds a fill is allowed to land on — the same shape as the carrier
 * list on --c-chrome, and for the same reason: a rule with no written boundary drifts.
 *
 * This replaces a growing set of ground exceptions. The exception form kept having to argue
 * that a pair *does not occur* ("nothing renders a budget bar on an accent ground"), which
 * means the list grows by one entry per combination that was never going to exist. Stating
 * where a fill MAY land is finite; stating where it may not is not.
 *
 * It also stops the exception ROTTING. The one this grew out of pinned `measured: 2.99` for
 * `light:bud-near` and lapsed the moment either side of that pair moved — which is exactly
 * what happened when --c-accent-soft went warm. A rule about edges does not go stale that way.
 *
 * `edgeHeld` names the grounds where the fill sits below 3:1 and its own edge carries the
 * separation instead — a meter's track, a fill's hairline (R3b). Everything in `grounds`
 * must clear the bar outright.
 *
 * A fill with no entry here keeps the original behaviour: measured against every ground.
 * That is deliberate — an undeclared fill is not an exempt one.
 *
 * If this gate reports a pair that is not on a list, that is a FINDING either way: the list
 * is too short, or the product renders something where it should not.
 */
const FILL_GROUNDS = {
  // A meter: a bar in a card, whose track is --c-bg-elevated. A segment ground carries
  // choices, never a measurement, so it is not on the list.
  "bud-ok": { grounds: ["c-bg-surface"], edgeHeld: ["c-bg-elevated"] },
  "bud-near": { grounds: ["c-bg-surface"], edgeHeld: ["c-bg-elevated"] },
  // The error FILL. Not a destructive button: that pair cannot exist at all in dark, because
  // 3:1 on --c-bg-overlay needs L >= 0.159 — lighter, which is the direction that collapses
  // the CVD distance to --c-expense — and no border is both dark enough to read on a red fill
  // and light enough to separate from the overlay (measured 1.31-2.12). So the destructive
  // confirm is an INK button carrying the count, which is v4.0's own vocabulary: interaction
  // is weight and fill, not hue. See confirm-dialog.tsx.
  "c-danger": {
    grounds: ["c-bg-surface", "c-bg-base", "c-danger-soft"],
    edgeHeld: ["c-bg-elevated"],
  },
};

/**
 * Recorded ground exceptions, keyed `${mode}:${token}`. Same discipline as everywhere else in
 * this repo: no blanket skips, each states its measurement, the ground it fails on, the ground
 * it actually sits on, and what makes it lapse.
 */
const GROUND_EXCEPTIONS = {
  "dark:c-danger": {
    ground: "c-bg-elevated",
    measured: 2.9,
    reason:
      "2.90:1 on --c-bg-elevated, and the hairline does the work there (R3b) — the same relief " +
      "the ladder's lightest step takes. Dark danger cannot be solved on either axis: chroma " +
      "does not survive CVD (measured through this gate, #E11500 still tops out at CVD 9.6 " +
      "against a floor of 10), and lightness is the only axis that moves the CVD distance from " +
      "--c-expense, so the value has to go DOWN. It is held on the grounds that matter — 3.16 " +
      "on --c-bg-surface, 3.40 on --c-bg-base, 3.04 on its own --c-danger-soft. LAPSES if " +
      "--c-danger or --c-bg-elevated is re-stepped, or if a danger fill ever ships without its " +
      "hairline.",
  },
};

/**
 * How many identities the tone x texture space actually delivers.
 *
 * ADR-0017 claimed "four tones x three textures = twelve stable identities". True as
 * a count, false as a claim about separability: a pattern is part GROUND, so a
 * textured mark composites toward the surface — which moves it along LIGHTNESS, the
 * same axis the ladder already spends. The two channels are not orthogonal, so they
 * collide. Measured as rendered, the worst of the twelve pairs is ΔE 1.2 — two
 * different categories, one colour.
 *
 * There is no pattern design that escapes this. A texture whose mean differs from its
 * tone collides with the ladder; a texture whose mean matches its tone is invisible to
 * any mean-based metric — and at 8-12px, where legend chips live, the mean is all that
 * survives. So capacity is bounded, and the honest thing is to measure it rather than
 * to assert a number.
 *
 * Hence this floor is not "every pair clears X" (which would sit permanently red at
 * 1.2, the failure mode this repo refuses). It asserts the CAPACITY: at least
 * IDENTITY_MIN_POOL of the combinations must be mutually separable at
 * IDENTITY_FLOOR. Re-steps the ladder, changes the surfaces or retunes the patterns
 * and it re-measures itself.
 */
const IDENTITY_FLOOR = 8.0;
const IDENTITY_MIN_POOL = 6;

/**
 * Half an 8-bit sRGB step, in OKLCh L.
 *
 * A bound expressed in a continuous space has to be satisfiable in a discrete one.
 * Measured at the dark `--c4` hue, consecutive 8-bit neighbours are 0.00308 apart in
 * L: `#cbd4e2` is 0.86727 and `#ccd5e3` is 0.87035, so a stated ceiling of L 0.870
 * lands BETWEEN two representable colours and no value can meet it. We handed the
 * designer exactly that ceiling and then failed her nearest-representable answer by
 * 0.00035 — our error in the requirement, not hers in the palette.
 *
 * Half a step is the honest tolerance: it means "the bound is met by the nearest
 * representable colour", which is the strongest thing a designer can actually
 * deliver. It is deliberately not a full step, which would let a value that really
 * is one rung over slide through.
 */
const SRGB_L_TOLERANCE = 0.00154;

/**
 * Recorded, reasoned deviations. Key is `${theme}:${check}`.
 * Adding one is a design decision — it belongs in an ADR first, and the `reason`
 * here must say which ADR and why the check's rationale does not apply.
 */
const CHROMA_REASON =
  "ADR-0017: Linnen is a warm LOW-SATURATION identity, and distinctiveness was the brand " +
  "audit's one PASS. Papier sits at mean chroma 0.039 — below even Linnen's old median of " +
  "0.058. The 0.100 floor exists because low chroma stops HUE doing identity work; in this " +
  "palette hue explicitly is not doing that job (two hue families across four steps) and " +
  "LIGHTNESS is, by design. Two earlier rounds were generated to satisfy this floor and both " +
  "were rejected as looking cheap — chasing it is what produces that. Papier scores BETTER " +
  "than either on the tests that matter (normal-vision 15.9, CVD 13.2, print greyscale 1.68).";

const BAND_REASON =
  "ADR-0017: the band exists so marks stay visible against the surface. Papier deliberately " +
  "exceeds it at both ends, and that is what makes it read as expensive rather than muddy. " +
  "The DEEP step is more visible, not less (11.87:1 vs the card) — the band's rationale simply " +
  "does not apply downward. The PALE step is the documented relief case: it is fill-only, never " +
  "text, and identity is carried by NAMING the mark rather than by its contrast — which is not a " +
  "hope but a second gate: check-category-labelling.mjs fails if a categorical surface leaves its " +
  "marks unnamed, and since #726 the printed money flow puts the amount above each column and the " +
  "name beneath it, in place, on the one surface where a reader cannot hover. maxShortfall keeps " +
  "the extremes honest — a step may not drift into pure black or vanish into the paper. " +
  "(This reason cited 'direct labelling' while design-system.md said direct labelling did not " +
  "exist. A deviation accepted on a sentence nobody had measured is accepted for nothing; both " +
  "were corrected on 2026-08-29 and this one now names the gate that enforces it.)";

/**
 * PROVISIONAL pair floors — the third accepted deviation, and the only one with an
 * expiry.
 *
 * The chroma floor and the lightness band are settled design decisions: Papier is
 * meant to sit where it sits. This one is different. It exists only because a
 * PROVISIONAL dark token cannot clear the real floor, so it LAPSES with the dark
 * redesign rather than being renewed.
 *
 * Keep this list short. Three deviations against ~20 assertions is a gate with
 * documented edges; ten would be a gate that mostly says yes. ADR-0017 carries all
 * three with their lapse triggers so that ratio stays visible.
 */
const PAIR_EXCEPTIONS = {
  // Empty, and that is the point.
  //
  // ADR-0017 deviation 3 lived here: dark `expense` <-> `danger-text` floored at 5.5
  // instead of 6, explicitly PROVISIONAL and tied to the dark redesign. That redesign
  // landed with the v3.2 handoff and the pair now measures CVD 9.4 against the real
  // floor of 6, so the entry was DELETED rather than renewed — which is what its own
  // lapse trigger said to do.
  //
  // Keep this list short. An entry belongs here only with a lapse trigger that someone
  // will actually reach.
};

/**
 * Values WE chose that are still awaiting the designer's sign-off.
 *
 * Not an exception: the token meets every floor. It records that a value in a
 * designer-owned file was set by us, so the note cannot quietly become permanent.
 *
 * Self-removing by construction, which is the whole point. A "provisional" comment
 * that outlives the provisional state is exactly the stale annotation this palette
 * work keeps finding — three Cognac Noir hexes in globals.css comments, `// warm gold`
 * beside a sage, a themeColor still described as espresso. So this entry FAILS in
 * both directions rather than relying on someone remembering:
 *
 *   - the designer replies with her own value -> `value` no longer matches the token
 *     -> fail, and the fix is to delete the entry
 *   - the designer agrees, or does not reply  -> `until` passes -> fail, and the fix
 *     is to delete the entry (or chase the answer)
 *
 * There is no path where it lingers next to a settled value.
 */
const PROVISIONAL_VALUES = [
  // Empty. The dark --c-danger entry did its job and was deleted when the designer
  // signed off on #a95942 in v3.4.
  //
  // Worth recording what the mechanism did and did NOT catch. It fails on two of the
  // three outcomes — she replies with a different value (the token stops matching), or
  // nobody resolves it (the date passes). Both were negative-tested. The third,
  // AGREEMENT to our exact value, is invisible to it: nothing about the file changes,
  // so no check can distinguish "our unconfirmed value" from "her confirmed value"
  // when the two are the same string. The date was the only net under that case, and
  // it would have caught it about two weeks later. A gate cannot read an email; the
  // expiry is what makes that acceptable rather than silent.
];

const EXCEPTIONS = {
  // Same deviation, same reasoning, asserted per theme so neither can drift silently.
  "light:Chroma floor": { reason: CHROMA_REASON, maxShortfall: 0.08 },
  "dark:Chroma floor": { reason: CHROMA_REASON, maxShortfall: 0.08 },
  "light:Lightness band": { reason: BAND_REASON, maxShortfall: 0.1 },
  "dark:Lightness band": { reason: BAND_REASON, maxShortfall: 0.2 },
};

// ── colour math (OKLab/OKLCH + WCAG), mirrored from the dataviz method ──────────
const s2lin = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const lin = ([r, g, b]) => [r, g, b].map((v) => s2lin(v / 255));
const relLum = (rgb) => {
  const [r, g, b] = lin(rgb);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [hi, lo] = [relLum(a), relLum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
function oklabFromLin([r, g, b]) {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}
const oklch = (rgb) => {
  const [L, a, b] = oklabFromLin(lin(rgb));
  return [L, Math.hypot(a, b)];
};
const MACHADO = {
  protan: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deutan: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
};
const simulate = (rgb, kind) => {
  const [r, g, b] = lin(rgb);
  const M = MACHADO[kind];
  const c = (v) => Math.max(0, Math.min(1, v));
  return [
    c(M[0][0] * r + M[0][1] * g + M[0][2] * b),
    c(M[1][0] * r + M[1][1] * g + M[1][2] * b),
    c(M[2][0] * r + M[2][1] * g + M[2][2] * b),
  ];
};
const deltaE = (p, q, kind) => {
  const a = oklabFromLin(kind ? simulate(p, kind) : lin(p));
  const b = oklabFromLin(kind ? simulate(q, kind) : lin(q));
  return 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
};

// ── read the shipped tokens ────────────────────────────────────────────────────
const css = readFileSync(CSS, "utf8");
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
const triple = (block, name) => {
  const m = block.match(new RegExp(`--${name}:\\s*(\\d+)\\s+(\\d+)\\s+(\\d+)\\s*;`));
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
};
const readTheme = (selector) => {
  const block = blockOf(selector);
  const slots = [];
  for (let i = 1; i <= 24; i++) {
    const rgb = triple(block, `c${i}`);
    if (!rgb) break;
    slots.push({ name: `--c${i}`, rgb });
  }
  const semantic = {};
  for (const t of ["c-income", "c-expense", "c-danger", "c-danger-text", "c-warn", "c-transfer"]) {
    const rgb = triple(block, t);
    if (rgb) semantic[t] = rgb;
  }
  // Every --c-* token in the block, unfiltered. `semantic` above is the curated list
  // the pair checks use; this one exists so the decision-9 assertion can ask whether an
  // arbitrary token has a -text variant without being told the name in advance.
  const all = {};
  for (const m of block.matchAll(/--(c-[a-z0-9-]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g)) {
    all[m[1]] = [Number(m[2]), Number(m[3]), Number(m[4])];
  }
  return {
    slots,
    semantic,
    semanticAll: all,
    surface: triple(block, "c-bg-surface"),
    neutral: triple(block, "c-neutral"),
    // The SEVEN grounds the handoff has required since v3.2, not just the most generous one.
    // A fill is measured against the worst of them plus its own `-soft` ground, because a
    // semantic colour usually sits on its own soft ground (a badge, a pill) and that is
    // almost always the tightest pair.
    grounds: Object.fromEntries(
      GROUND_TOKENS.map((name) => [name, triple(block, name)]).filter(([, rgb]) => rgb),
    ),
    fills: Object.fromEntries(
      FILL_TOKENS.map((name) => [name, triple(block, name)]).filter(([, rgb]) => rgb),
    ),
    softs: Object.fromEntries(
      FILL_TOKENS.map((name) => [name, triple(block, `${name}-soft`)]).filter(([, rgb]) => rgb),
    ),
  };
};

const THEMES = [
  { mode: "light", selector: ":root {", ...readTheme(":root {") },
  { mode: "dark", selector: ".dark {", ...readTheme(".dark {") },
];

// ── run the checks ─────────────────────────────────────────────────────────────
const findings = [];
const notes = [];

/** R5's floor: below this, two adjacent rungs are not two rungs. */
const LADDER_MIN = 1.28;

/**
 * Her fixture, NOW PINNED — and the change of position is the point.
 *
 * The first version could not be pinned: `paren: 7` with four measurements, which was the light
 * h-ladder alone, and its first two transposed against every luminance formula. Pinning that
 * makes the gate red on arrival, and the repair anyone then reaches for is loosening the numbers
 * — which ends at loosening 1.28.
 *
 * She has since measured all fourteen, both themes, and it reproduces here to the digit. So the
 * COUNT can do what a count is for: fourteen pairs, four ladders. If a run counts something else,
 * a ladder gained a rung or lost one, and that is visible instead of averaged away.
 */
const LADDER_FIXTURE = { pairs: 14, ladders: 4, lowest: 1.294 };

/**
 * R5 — a ladder is about the distance between NEIGHBOURS.
 *
 * "Lichtheid is de basis, altijd: >= 1,28 contrast tussen opeenvolgende stappen." Two ladders
 * carry it: the heat ramp `--h1..--h5` and the allocation steps `--alloc-1..--alloc-4`. Below
 * 1.28 two adjacent steps stop being steps — in greyscale, under colour blindness, on a dimmed
 * screen — and a ramp whose rungs are not separable is a texture, not a measurement.
 *
 * WHY IT LIVES HERE and is not a thirteenth script: this file already opens `globals.css` per
 * theme and already owns `contrast()`. A separate file would buy one more line of gate output for
 * logic that re-reads a file this one has open.
 *
 * MEMBER COUNTS ARE ASSERTED, not discovered-and-accepted. A gate that measures whatever it finds
 * would count four pairs after someone deleted the `--alloc-*` family, say "all pass", and be
 * green on half the rule. `--alloc-*` is CSS-only — no mirror in `colors.ts`, reached only through
 * Tailwind's `bg-alloc-N` — so it is exactly the family that can vanish quietly.
 *
 * HER FIXTURE IS NOT PINNED, deliberately, and this is the one place her count cannot be used as
 * one. `regels.json` gives `paren: 7` with `gemeten: [1.33, 1.31, 1.54, 1.79]` — four values for
 * seven pairs, because it is the LIGHT h-ladder alone, and its first two are transposed against
 * every luminance formula (both measure ~1.32, in the other order). Pinning those numbers makes
 * the gate red on arrival, and the repair anyone reaches for then is loosening the numbers —
 * which lands on loosening 1.28. So the PREDICATE and the pair COUNT are asserted, and the
 * measurements are printed for her to reconcile.
 *
 * WHAT THIS CANNOT SEE, and the first one is the one that matters:
 *  - ORDER. The predicate is symmetric and neighbour-local, so a JUMBLED ladder passes. Swapping
 *    `--h2` and `--h3` gives 1.74 / 1.32 / 2.03 / 1.78: green, and with a HIGHER minimum than
 *    today, while the heat ribbon reads as noise instead of a ramp. `check-color-mirror` will not
 *    catch it either — it pins `colors.ts` positionally, so a swap present in both is agreement.
 *    The repair is a monotone-luminance assertion per ladder, which is ADDING to her rule; it has
 *    gone to her as a question rather than been slipped in.
 *  - the RENDERED page. This measures declared tokens; components paint composited fills — the
 *    trend ribbon paints `rgb(var(--h4) / 0.5)`, and several cards use only a subset of the ramp.
 *    What a reader sees as "neighbouring steps" is whichever subset a component uses, at whatever
 *    alpha, and two adjacent marks can sit closer than 1.28 with this green.
 */
const LADDERS = [
  { family: "h", members: 5 },
  { family: "alloc", members: 4 },
];
let ladderPairs = 0;
let ladderCount = 0;
let ladderLowest = Infinity;

for (const theme of THEMES) {
  const block = blockOf(theme.selector);
  for (const { family, members } of LADDERS) {
    /* `[1-9]` after the family name on purpose: it keeps `--hair`, `--ladder-hairline` and
       `--alloc-hairline` out of a ladder they are not steps of. */
    const found = [
      ...block.matchAll(
        new RegExp(`--${family}(?:-)?([1-9][0-9]*):\\s*(\\d+)\\s+(\\d+)\\s+(\\d+)\\s*;`, "g"),
      ),
    ]
      .map((m) => ({ i: Number(m[1]), rgb: [Number(m[2]), Number(m[3]), Number(m[4])] }))
      .sort((a, b) => a.i - b.i);

    if (found.length !== members) {
      findings.push(
        `${theme.mode} · R5: the --${family} ladder has ${found.length} step(s), not ${members}. ` +
          `A ladder that loses a rung is not a shorter ladder, it is a different one.`,
      );
      continue;
    }
    const steps = [];
    for (let i = 0; i + 1 < found.length; i++) {
      const ratio = contrast(found[i].rgb, found[i + 1].rgb);
      steps.push(ratio);
      if (ratio < LADDER_MIN) {
        findings.push(
          `${theme.mode} · R5: --${family}${found[i].i} to --${family}${found[i + 1].i} is ` +
            `${ratio.toFixed(3)}:1, under the ${LADDER_MIN} floor. Below it two adjacent steps ` +
            `stop being steps in greyscale, under colour blindness and on a dimmed screen.`,
        );
      }
    }
    notes.push(
      `R5 ${theme.mode} --${family}: ${steps.map((r) => r.toFixed(3)).join(" / ")} ` +
        `(${steps.length} pairs, lowest ${Math.min(...steps).toFixed(3)})`,
    );

    /**
     * R5b — within a ladder the lightness runs MONOTONE. Her rule, added because R5 could not
     * see the defect that matters most.
     *
     * R5's predicate is symmetric and neighbour-local, so a JUMBLED ladder passes it. Swapping
     * --h2 and --h3 gives 1.74 / 1.32 / 2.03 / 1.78 — green, and with a HIGHER minimum than the
     * real order, while the ribbon reads as noise instead of a ramp. The mirror does not catch
     * it either: it pins `colors.ts` positionally, so a swap present in both files is agreement.
     *
     * "Niet alleen buren — de hele volgorde": strictly increasing or strictly decreasing across
     * the whole series, so a ladder that turns back on itself fails even where every neighbour
     * pair clears 1.28.
     */
    const lum = found.map((f) => relLum(f.rgb));
    const up = lum.every((v, i) => i === 0 || v > lum[i - 1]);
    const down = lum.every((v, i) => i === 0 || v < lum[i - 1]);
    if (!up && !down) {
      const turn = lum.findIndex(
        (v, i) => i > 1 && Math.sign(v - lum[i - 1]) !== Math.sign(lum[i - 1] - lum[i - 2]),
      );
      findings.push(
        `${theme.mode} · R5b: the --${family} ladder is not monotone — it turns at ` +
          `--${family}${found[turn]?.i ?? "?"}. Every neighbour pair can still clear 1.28 while ` +
          `the ramp reads as noise, which is exactly what R5 alone cannot see.`,
      );
    } else {
      notes.push(`R5b ${theme.mode} --${family}: monotone ${up ? "up" : "down"}`);
    }
    ladderPairs += steps.length;
    ladderCount += 1;
    ladderLowest = Math.min(ladderLowest, ...steps);
  }
}
const hex = (rgb) => "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");

for (const theme of THEMES) {
  const { mode, slots, surface } = theme;
  if (!slots.length || !surface) {
    findings.push(`${mode}: could not read --c1.. or --c-bg-surface from ${CSS}`);
    continue;
  }
  const except = (check, detail, value) => {
    const e = EXCEPTIONS[`${mode}:${check}`];
    if (!e) return false;
    if (e.maxShortfall != null && value != null && value > e.maxShortfall + SRGB_L_TOLERANCE)
      return false;
    notes.push(`${mode} · ${check}: ACCEPTED DEVIATION — ${detail}\n      ${e.reason}`);
    return true;
  };

  if (slots.length > MAX_SLOTS) {
    findings.push(
      `${mode}: ${slots.length} categorical slots — the palette is capped at ${MAX_SLOTS} ` +
        `(ADR-0017). Identity beyond four comes from the TEXTURE channel (4 x 3 = 12), and\n` +
        `        a chart's own cap folds its tail into --c-neutral ("Other") — never a new hue.`,
    );
  }

  const [lo, hi] = BAND[mode];
  const off = slots.filter((s) => {
    const L = oklch(s.rgb)[0];
    return L < lo - 1e-6 || L > hi + 1e-6;
  });
  if (off.length) {
    const worstOff = Math.max(
      ...off.map((s) => {
        const L = oklch(s.rgb)[0];
        return L < lo ? lo - L : L - hi;
      }),
    );
    const detail =
      `${off.length} slot(s) outside L ${lo}–${hi}: ` +
      off.map((s) => `${s.name} ${hex(s.rgb)} L${oklch(s.rgb)[0].toFixed(3)}`).join(", ") +
      ` (worst ${worstOff.toFixed(3)} beyond)`;
    if (!except("Lightness band", detail, worstOff)) findings.push(`${mode}: ${detail}`);
  }

  const lowC = slots.filter((s) => oklch(s.rgb)[1] < CHROMA_FLOOR - 1e-6);
  if (lowC.length) {
    const worst = Math.max(...lowC.map((s) => CHROMA_FLOOR - oklch(s.rgb)[1]));
    const detail =
      `${lowC.length}/${slots.length} slots below C ${CHROMA_FLOOR} ` +
      `(worst ${worst.toFixed(3)} under the floor)`;
    if (!except("Chroma floor", detail, worst)) findings.push(`${mode}: ${detail}`);
  }

  let worstCvd = null;
  let worstNorm = null;
  for (let i = 0; i < slots.length - 1; i++) {
    for (const kind of ["protan", "deutan"]) {
      const d = deltaE(slots[i].rgb, slots[i + 1].rgb, kind);
      if (!worstCvd || d < worstCvd.d) worstCvd = { d, kind, a: slots[i], b: slots[i + 1] };
    }
    const n = deltaE(slots[i].rgb, slots[i + 1].rgb);
    if (!worstNorm || n < worstNorm.d) worstNorm = { d: n, a: slots[i], b: slots[i + 1] };
  }
  if (worstCvd && worstCvd.d < CVD_TARGET) {
    findings.push(
      `${mode}: adjacent CVD ΔE ${worstCvd.d.toFixed(1)} < ${CVD_TARGET} ` +
        `(${worstCvd.a.name} ${hex(worstCvd.a.rgb)} ↔ ${worstCvd.b.name} ${hex(worstCvd.b.rgb)}, ${worstCvd.kind})`,
    );
  }
  if (worstNorm && worstNorm.d < NORMAL_FLOOR) {
    findings.push(
      `${mode}: adjacent normal-vision ΔE ${worstNorm.d.toFixed(1)} < ${NORMAL_FLOOR} ` +
        `(${worstNorm.a.name} ${hex(worstNorm.a.rgb)} ↔ ${worstNorm.b.name} ${hex(worstNorm.b.rgb)}) ` +
        `— hard to tell apart even with full colour vision`,
    );
  }

  // Reported, never failed: a categorical slot is held to the LABEL, not to 3:1.
  // WCAG's non-text bar covers graphics with no textual alternative; a named slot has
  // one. That scope is only honest while the name is guaranteed, which is what
  // check-category-labelling.mjs enforces — so this stays a printed measurement and
  // the assertion lives there. NOTE the ground: `surface` is the most GENEROUS of the
  // set, so these figures are best-case. --c3 runs ~0.5 lower on segment/accent-soft.
  // ── the seven grounds: every semantic FILL against the worst of them ──────────
  // This is the assertion the rule always implied and no gate ever made.
  for (const [name, rgb] of Object.entries(theme.fills)) {
    const declared = FILL_GROUNDS[name];
    const own = theme.softs[name];
    let candidates;
    if (declared) {
      // Only the grounds this fill is declared to land on. `edgeHeld` ones are measured and
      // reported, never failed — their own track or hairline carries the separation.
      const allowed = new Set(declared.grounds);
      candidates = Object.entries(theme.grounds).filter(([g]) => allowed.has(g));
      if (allowed.has(`${name}-soft`) && own) candidates.push([`${name}-soft`, own]);
      for (const g of declared.edgeHeld ?? []) {
        const grgb = theme.grounds[g];
        if (grgb) {
          notes.push(
            `${mode} · --${name} on --${g}: ${contrast(rgb, grgb).toFixed(2)}:1 — held by its ` +
              `own edge (track / hairline), which is why it is on the declared list.`,
          );
        }
      }
    } else {
      candidates = Object.entries(theme.grounds);
      if (own) candidates.push([`${name}-soft`, own]);
    }
    let worst = { ground: null, ratio: Infinity };
    for (const [gname, grgb] of candidates) {
      const ratio = contrast(rgb, grgb);
      if (ratio < worst.ratio) worst = { ground: gname, ratio };
    }
    if (worst.ratio >= CONTRAST_MIN) continue;
    const ex = GROUND_EXCEPTIONS[`${mode}:${name}`];
    // An exception covers the EXACT pair it was argued for; if either side moves, it lapses.
    if (ex && ex.ground === worst.ground && Math.abs(ex.measured - worst.ratio) < 0.005) {
      notes.push(
        `${mode} · ${name}: RECORDED GROUND EXCEPTION — ${worst.ratio.toFixed(2)}:1 on ` +
          `--${worst.ground}\n      ${ex.reason}`,
      );
      continue;
    }
    findings.push(
      `${mode}: --${name} ${hex(rgb)} measures ${worst.ratio.toFixed(2)}:1 against ` +
        `--${worst.ground}, below ${CONTRAST_MIN}:1. A fill is measured against the WORST of ` +
        `the seven grounds and its own -soft ground — naming the ground is the whole rule.` +
        (ex
          ? `\n        NOTE: an exception is recorded for ${mode}:${name}, but for ` +
            `${ex.measured}:1 on --${ex.ground}. One side has moved, so the reasoning no ` +
            `longer covers this pair — re-argue it or fix it.`
          : ""),
    );
  }
  notes.push(
    `${mode} · ${Object.keys(theme.fills).length} fill(s) measured against ` +
      `${Object.keys(theme.grounds).length} grounds + own -soft`,
  );

  const lowCon = slots.filter((s) => contrast(s.rgb, surface) < CONTRAST_MIN);
  if (lowCon.length) {
    notes.push(
      `${mode} · vs --c-bg-surface (the most generous ground): ${lowCon
        .map((s) => `${s.name} ${contrast(s.rgb, surface).toFixed(2)}:1`)
        .join(", ")} below ${CONTRAST_MIN}:1 — expected. A categorical slot is scoped to ` +
        `the LABEL, not the fill bar (design-system.md); check-category-labelling.mjs ` +
        `asserts every categorical surface names its marks.`,
    );
  }

  // ── identity capacity: tone x texture, measured AS RENDERED ──────────────────
  {
    const combos = [];
    for (const [texture, cover] of Object.entries(COVERAGE)) {
      for (const s of slots) {
        combos.push({
          label: `${s.name.replace("--", "")}/${texture}`,
          rgb: s.rgb.map((v, i) => Math.round(v * cover + surface[i] * (1 - cover))),
        });
      }
    }
    const dist = combos.map((a) => combos.map((b) => (a === b ? Infinity : deltaE(a.rgb, b.rgb))));
    // largest mutually-separable subset at a given floor (12 combos -> 4096 subsets)
    const capacity = (floor) => {
      let best = 0;
      let bestSet = [];
      for (let m = 1; m < 1 << combos.length; m++) {
        const idx = [];
        for (let i = 0; i < combos.length; i++) if (m & (1 << i)) idx.push(i);
        if (idx.length <= best) continue;
        let ok = true;
        for (let a = 0; a < idx.length && ok; a++)
          for (let b = a + 1; b < idx.length && ok; b++)
            if (dist[idx[a]][idx[b]] < floor) ok = false;
        if (ok) {
          best = idx.length;
          bestSet = idx;
        }
      }
      return { best, bestSet };
    };
    let worst = { d: Infinity };
    for (let a = 0; a < combos.length; a++)
      for (let b = a + 1; b < combos.length; b++)
        if (dist[a][b] < worst.d) worst = { d: dist[a][b], a: combos[a], b: combos[b] };

    const { best, bestSet } = capacity(IDENTITY_FLOOR);
    const curve = [4, 5, 6, 8, 12]
      .map((n) => {
        // best achievable minimum separation for a subset of exactly n
        let m = 0;
        for (let mask = 1; mask < 1 << combos.length; mask++) {
          const idx = [];
          for (let i = 0; i < combos.length; i++) if (mask & (1 << i)) idx.push(i);
          if (idx.length !== n) continue;
          let lo = Infinity;
          for (let a = 0; a < n; a++)
            for (let b = a + 1; b < n; b++) lo = Math.min(lo, dist[idx[a]][idx[b]]);
          if (lo > m) m = lo;
        }
        return `${n}→${m.toFixed(1)}`;
      })
      .join(" · ");

    if (best < IDENTITY_MIN_POOL) {
      findings.push(
        `${mode}: only ${best} of the ${combos.length} tone×texture identities are mutually ` +
          `separable at ΔE ${IDENTITY_FLOOR} (need ${IDENTITY_MIN_POOL}). A pattern is part ` +
          `GROUND, so a textured mark composites toward the surface — along LIGHTNESS, the same ` +
          `axis the ladder spends. Capacity by pool size: ${curve}.`,
      );
    } else {
      notes.push(
        `${mode} · Identity capacity: ${best} of ${combos.length} tone×texture combinations are ` +
          `mutually separable at ΔE ${IDENTITY_FLOOR} (floor ${IDENTITY_MIN_POOL}) — ` +
          `${bestSet.map((i) => combos[i].label).join(", ")}\n` +
          `      best achievable minimum, by pool size: ${curve}\n` +
          `      All ${combos.length} together measure ΔE ${worst.d.toFixed(1)} at worst ` +
          `(${worst.a.label} ↔ ${worst.b.label}), so "twelve identities" is a COUNT, not a ` +
          `separability claim — texture moves lightness, which the ladder already spends.`,
      );
    }
  }

  // ── semantic pairs, asserted in BOTH themes ────────────────────────────────
  const sem = theme.semantic ?? {};
  for (const { a, b, min, why } of SEMANTIC_PAIRS) {
    if (!sem[a] || !sem[b]) {
      findings.push(`${mode}: could not read --${a} / --${b} from ${CSS}`);
      continue;
    }
    const d = deltaE(sem[a], sem[b]);
    const dc = Math.min(deltaE(sem[a], sem[b], "protan"), deltaE(sem[a], sem[b], "deutan"));
    // Floor the WORSE of normal vision and CVD. Flooring `d` alone left 12 pairs
    // unfailable by construction — fine to normal vision, collapsed under simulated
    // colour blindness — including this list's own dark expense↔danger-text (CVD 5.7)
    // and light expense↔transfer (protan 3.2). `dc` was computed and then discarded
    // into a pass note, which reads as coverage without being any.
    const worst = Math.min(d, dc);
    const exception = PAIR_EXCEPTIONS[`${mode}:${a}↔${b}`];
    const floor = exception ? exception.min : min;
    if (worst < floor) {
      findings.push(
        `${mode}: --${a} ${hex(sem[a])} and --${b} ${hex(sem[b])} are only ΔE ${d.toFixed(1)} ` +
          `(CVD ${dc.toFixed(1)}) apart (floor ${floor}) — ${why}`,
      );
    } else if (exception) {
      notes.push(
        `${mode} · --${a} ↔ --${b}: ΔE ${d.toFixed(1)} (CVD ${dc.toFixed(1)}) — ` +
          `PROVISIONAL FLOOR ${exception.min}, not ${min} — ${why}\n      ${exception.reason}`,
      );
    } else {
      notes.push(`${mode} · --${a} ↔ --${b}: ΔE ${d.toFixed(1)} (CVD ${dc.toFixed(1)}) — ${why}`);
    }
  }

  const summary =
    `${mode}: ${slots.length} slots · adjacent CVD ΔE ${worstCvd ? worstCvd.d.toFixed(1) : "n/a"} · ` +
    `normal ΔE ${worstNorm ? worstNorm.d.toFixed(1) : "n/a"} · ` +
    `L ${Math.min(...slots.map((s) => oklch(s.rgb)[0])).toFixed(2)}–` +
    `${Math.max(...slots.map((s) => oklch(s.rgb)[0])).toFixed(2)}`;
  notes.unshift(summary);
}

// ── provisional values: must still be ours, and must not outlive their date ────────
{
  // No Date.now() shortcut on the value side — the token is read from the CSS, so an
  // entry cannot describe a value that is no longer there.
  const today = new Date().toISOString().slice(0, 10);
  for (const p of PROVISIONAL_VALUES) {
    const theme = THEMES.find((t) => t.mode === p.mode);
    const rgb = theme?.semanticAll?.[p.token];
    if (!rgb) {
      findings.push(
        `PROVISIONAL_VALUES lists ${p.mode} --${p.token}, which no longer exists in ${CSS}. ` +
          `Delete the entry.`,
      );
      continue;
    }
    if (hex(rgb) !== p.value) {
      findings.push(
        `${p.mode} --${p.token} is ${hex(rgb)}, but PROVISIONAL_VALUES still records ${p.value} ` +
          `as OUR placeholder awaiting sign-off.\n        The value moved, so the question was ` +
          `answered — delete the entry rather than leaving a "provisional" note beside a ` +
          `settled colour.`,
      );
    } else if (today > p.until) {
      findings.push(
        `${p.mode} --${p.token} has been provisional since before ${p.until} and is still ` +
          `unconfirmed.\n        Either the sign-off arrived (delete the entry) or it did not ` +
          `(chase it). A placeholder that outlives its date is indistinguishable from a decision.`,
      );
    } else {
      notes.push(
        `${p.mode} · --${p.token} ${p.value}: PROVISIONAL — our value, awaiting the designer, ` +
          `expires ${p.until}\n      ${p.why}`,
      );
    }
  }
}

// ── income/expense: close BY DESIGN, so assert the guard rather than the distance ──
{
  const signGate = resolve(HERE, "check-amount-sign.mjs");
  // Measured PER THEME. This block used to read only the light theme and then print
  // "both" — a two-theme claim from a one-theme measurement, which is the exact failure
  // the header above says this gate exists to prevent. Dark is the worse of the two
  // (deutan 2.4 against light's protan 2.7), so the light-only version understated it.
  const perTheme = THEMES.map((t) => {
    const inc = t.semantic?.["c-income"];
    const exp = t.semantic?.["c-expense"];
    if (!inc || !exp) return null;
    return { mode: t.mode, d: Math.min(deltaE(inc, exp, "protan"), deltaE(inc, exp, "deutan")) };
  }).filter(Boolean);
  const d = perTheme.length ? Math.min(...perTheme.map((x) => x.d)) : null;
  if (!existsSync(signGate)) {
    findings.push(
      `${SIGN_GATE} is missing. income and expense are a red/green pair by design ` +
        `(ΔE ${d ? d.toFixed(1) : "~2"} under protanopia); the sign glyph is the ONLY channel ` +
        `that separates them, so removing that gate silently removes the protection.`,
    );
  } else if (d != null) {
    for (const { mode, d: themeD } of perTheme) {
      notes.push(
        `${mode} · --c-income ↔ --c-expense: ΔE ${themeD.toFixed(1)} under CVD — intentionally ` +
          `close; polarity is carried by the sign glyph, guarded by ${SIGN_GATE}`,
      );
    }
  }
}

// ── ADR-0017 decision 9: dual-use tokens need a TEXT variant, in BOTH themes ──────
//
// A fill is held to 3:1, type to 4.5:1. A token doing both jobs is being asked to
// satisfy two bars with one value, and the fill role always wins — a fill that is
// legible enough LOOKS fine, while type that misses 4.5:1 also looks fine.
//
// This has already gone wrong twice, in opposite directions: the danger split shipped
// light-only, the income split nearly shipped dark-only. Hence: unconditional, both
// themes, mechanical. A variant whose value equals the fill is a valid answer (dark
// --c-accent-text does exactly that) — the rule forces the QUESTION to be asked, not a
// particular answer.
{
  const SRC = resolve(HERE, "../src");
  const files = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = resolve(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(tsx?|jsx?)$/.test(entry.name)) files.push(full);
    }
  };
  walk(SRC);
  const source = files.map((f) => readFileSync(f, "utf8")).join("\n");

  // Candidate semantic names: every --c-<name> that is not a structural token and not
  // already a role variant. Derived from the CSS so a new token is covered on the day
  // it is added, rather than when someone remembers to update a list here.
  const STRUCTURAL = /^(bg|border|text|skeleton|statusbar|neutral)\b/;
  const semanticNames = [
    ...new Set(
      [...css.matchAll(/--c-([a-z][a-z0-9-]*)\s*:/g)]
        .map((m) => m[1])
        .filter((n) => !STRUCTURAL.test(n))
        .filter((n) => !/-(text|soft|fill|mid|light|strong)$/.test(n))
        .filter((n) => !/^c\d+$/.test(n)),
    ),
  ].sort();

  const used = (prefixes, name) =>
    prefixes.some((p) => new RegExp(`(^|[^a-z-])${p}-${name}([^a-z-]|$)`).test(source));

  for (const name of semanticNames) {
    const asText = used(["text"], name);
    const asFill = used(["bg", "border", "fill", "stroke"], name);
    if (!asText || !asFill) continue;
    for (const theme of THEMES) {
      if (theme.semanticAll?.[`c-${name}-text`]) continue;
      findings.push(
        `${theme.mode}: --c-${name} is used as BOTH text and fill but has no ` +
          `--c-${name}-text variant (ADR-0017 decision 9). A fill is held to 3:1 and ` +
          `type to 4.5:1; one value cannot answer both. If the fill already clears ` +
          `4.5:1 as type, define the variant with the same value — the rule forces ` +
          `the question, not a particular answer.`,
      );
    }
  }
}

/**
 * THE CATEGORY FAMILIES — her ten `--cat-*` tokens of 14 September 2026, held as she stated them.
 *
 * Not ladder slots: `--cat-` matches neither the `--c<n>` slot loop nor the `--c-` semantic scan,
 * so without this section the gate was BLIND to them — no cap, no contrast, no theme parity. What
 * she claimed and what is measured: as a fill on the card, nine of ten clear 3:1 in light and all
 * ten in dark. Bronze (`--cat-vrij`) does not — 2.64:1 on the card, not the 2.9 her note gives,
 * which reproduces only against pure white — and she gives it the hairline (R3b), the same relief
 * `--c4` and `--alloc-4` take. So it is a RECORDED exception below, pinned to the pair, and it
 * lapses the moment either side moves.
 *
 * The grounds are the three a family mark actually stands on: the card (`--c-card-bg` — the
 * card's own ground, not `--c-bg-surface`), the floating panel the picker and the excluded list
 * open in (`--c-bg-overlay`), and the armed picker row (`--c-bg-elevated`). Measured against the
 * worst of them.
 *
 * NOT asserted, printed for her: the ten sit close to each other under colour blindness (deutan
 * wonen↔sparen under 1) and several sit within 6 of a semantic token (dark vrij is 2.7 from
 * warn). Both are her values and her call — a family mark stands beside its NAME, which is the
 * identity channel (the label scope, design-system.md), and a floor here would only ever be red
 * on arrival.
 *
 * ONE IS PINNED, by her ruling of 19 September 2026: dark `--cat-inkomen` is byte-equal to dark
 * `--c-income`, and that is not a collision but a coincidence — two names for one concept. It is
 * asserted so the next clean-up does not "fix" the duplicate by re-stepping one side: if one
 * moves, both move, or she rules again.
 */
const FAMILY_COINCIDENCES = [{ mode: "dark", family: "inkomen", token: "c-income" }];
const FAMILY_MEMBERS = [
  "wonen",
  "vast",
  "bood",
  "eten",
  "shop",
  "vrij",
  "vervoer",
  "gezond",
  "inkomen",
  "sparen",
];
const FAMILY_GROUNDS = ["c-card-bg", "c-bg-overlay", "c-bg-elevated"];
const FAMILY_EXCEPTIONS = {
  "light:cat-vrij": {
    ground: "c-bg-elevated",
    measured: 2.44,
    reason:
      "Bronze, her --cat-vrij: 2.64:1 on the card, 2.72:1 on the overlay, 2.44:1 on the armed " +
      "row — under 3:1 on every ground it stands on. Her note names it as the one that falls " +
      "short and gives it the " +
      "hairline (R3b), the relief --c4 and --alloc-4 already take; every mark that draws a " +
      "family carries CATEGORY_MARK_HAIRLINE. LAPSES if --cat-vrij or a ground is re-stepped, " +
      "or if a family mark ever ships without its hairline.",
  },
};
{
  const familiesByMode = {};
  for (const theme of THEMES) {
    const block = blockOf(theme.selector);
    const found = {};
    for (const m of block.matchAll(/--cat-([a-z]+):\s*(\d+)\s+(\d+)\s+(\d+)\s*;/g)) {
      found[m[1]] = [Number(m[2]), Number(m[3]), Number(m[4])];
    }
    familiesByMode[theme.mode] = found;
    const missing = FAMILY_MEMBERS.filter((f) => !found[f]);
    const extra = Object.keys(found).filter((f) => !FAMILY_MEMBERS.includes(f));
    if (missing.length || extra.length) {
      findings.push(
        `${theme.mode}: the category families are her TEN, no more and no fewer — ` +
          (missing.length ? `missing --cat-${missing.join(", --cat-")}` : "") +
          (missing.length && extra.length ? "; " : "") +
          (extra.length
            ? `unknown --cat-${extra.join(", --cat-")} (an eleventh colour needs her table to grow)`
            : "") +
          ".",
      );
    }
    const grounds = FAMILY_GROUNDS.map((g) => [g, triple(block, g)]).filter(([, rgb]) => rgb);
    if (grounds.length !== FAMILY_GROUNDS.length) {
      findings.push(
        `${theme.mode}: could not read every family ground (${FAMILY_GROUNDS.join(", ")})`,
      );
    }
    let low = 0;
    for (const name of FAMILY_MEMBERS) {
      const rgb = found[name];
      if (!rgb) continue;
      let worst = { ground: null, ratio: Infinity };
      for (const [gname, grgb] of grounds) {
        const ratio = contrast(rgb, grgb);
        if (ratio < worst.ratio) worst = { ground: gname, ratio };
      }
      if (worst.ratio >= CONTRAST_MIN) continue;
      low += 1;
      const ex = FAMILY_EXCEPTIONS[`${theme.mode}:cat-${name}`];
      if (ex && ex.ground === worst.ground && Math.abs(ex.measured - worst.ratio) < 0.005) {
        notes.push(
          `${theme.mode} · --cat-${name}: RECORDED FAMILY EXCEPTION — ${worst.ratio.toFixed(2)}:1 on ` +
            `--${worst.ground}\n      ${ex.reason}`,
        );
        continue;
      }
      findings.push(
        `${theme.mode}: --cat-${name} ${hex(rgb)} measures ${worst.ratio.toFixed(2)}:1 against ` +
          `--${worst.ground}, below ${CONTRAST_MIN}:1 — a family mark is a fill on the card, the ` +
          `overlay and the armed row, and her note claims 3:1 for all but bronze.` +
          (ex
            ? `\n        NOTE: an exception is recorded for ${theme.mode}:cat-${name}, but for ` +
              `${ex.measured}:1 on --${ex.ground}. One side has moved — re-argue it or fix it.`
            : ""),
      );
    }
    notes.push(
      `${theme.mode} · ${Object.keys(found).length} category families against ` +
        `${grounds.length} grounds, ${low} under ${CONTRAST_MIN}:1`,
    );
  }
  const light = familiesByMode.light ?? {};
  const dark = familiesByMode.dark ?? {};
  for (const { mode, family, token } of FAMILY_COINCIDENCES) {
    const theme = THEMES.find((th) => th.mode === mode);
    const familyRgb = (familiesByMode[mode] ?? {})[family];
    const tokenRgb = theme ? theme.semanticAll[token] : null;
    if (!familyRgb || !tokenRgb) {
      findings.push(
        `${mode}: could not read --cat-${family} or --${token} for the pinned coincidence`,
      );
    } else if (familyRgb.join(" ") !== tokenRgb.join(" ")) {
      findings.push(
        `${mode}: --cat-${family} ${hex(familyRgb)} no longer equals --${token} ${hex(tokenRgb)}. She ` +
          `pinned them as one concept under two names (19 September 2026): move both, or ask her.`,
      );
    } else {
      notes.push(
        `${mode} · --cat-${family} = --${token} (${hex(familyRgb)}): PINNED COINCIDENCE, hers`,
      );
    }
  }
  for (const name of FAMILY_MEMBERS) {
    if (light[name] && dark[name] && light[name].join(" ") === dark[name].join(" ")) {
      findings.push(
        `--cat-${name} carries the same value in both themes (${hex(light[name])}); she delivered ` +
          `a dark value for each of the ten, and a light fill on the dark card is the drift the ` +
          `paper block exists to prevent in the other direction.`,
      );
    }
  }
}

/* Her fixture, asserted rather than printed: a count nobody compares is just a number. */
if (ladderCount !== LADDER_FIXTURE.ladders || ladderPairs !== LADDER_FIXTURE.pairs) {
  findings.push(
    `R5: measured ${ladderPairs} pair(s) across ${ladderCount} ladder(s), where her fixture has ` +
      `${LADDER_FIXTURE.pairs} across ${LADDER_FIXTURE.ladders}. A ladder gained or lost a rung.`,
  );
}
notes.push(
  `R5 fixture: ${ladderPairs}/${LADDER_FIXTURE.pairs} pairs, ${ladderCount}/` +
    `${LADDER_FIXTURE.ladders} ladders, lowest ${ladderLowest.toFixed(3)} ` +
    `(hers ${LADDER_FIXTURE.lowest} — dark --h1 to --h2, the tight side)`,
);

if (findings.length) {
  console.error(`[palette] ${findings.length} problem(s) with the categorical palette:`);
  for (const f of findings) console.error(`  - ${f}`);
  console.error(
    `\nFix: re-step the offending slot (hold its hue, move its lightness) and re-run.\n` +
      `A deliberate deviation needs an ADR and an EXCEPTIONS entry in ${"scripts/check-palette.mjs"}.`,
  );
  process.exit(1);
}
console.log("[palette] categorical palette separable in both themes");
for (const n of notes) console.log(`  ${n}`);
