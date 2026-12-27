#!/usr/bin/env node
/**
 * check-grond — her ground decision of 11-12 September 2026, as nine assertions over the source.
 *
 * The page was `--c-bg-base` from edge to edge in both themes: fifteen cards floating on one flat
 * field, lying on nothing. Three layers replace it — a passe-partout, one light source, and a
 * fixed engraved curve — and §4 of her spec spends as many words on where they do NOT lie.
 *
 * WHICH OF HER NINE THIS FILE CAN CARRY, and why the split is where it is. A1, A2, A4, A7, A8 and
 * A9 are properties of the stylesheet and are asserted here, on every run. A3, A5 and A6 need a
 * rendered window — a viewport width, a period change, three window heights — and were measured
 * against the review instance instead; their numbers are recorded at the bottom of this file so
 * that "measured" is a date and a figure rather than a word. A3 is the one that cannot be
 * exercised at all on this app, and it is reported rather than quietly passed.
 *
 * THE VALUES ARE HERS AND ARE LITERAL ON PURPOSE. A data-URI SVG is a separate document, so
 * `var(--c-accent)` does not resolve inside it and the colour has to be baked into the encoded
 * text — once per theme. That is exactly the kind of duplicated constant that drifts, which is why
 * all four are pinned here.
 *
 * Runs standalone: cd frontend && node scripts/check-grond.mjs
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  GROUND_ALPHA,
  INK,
  LEFT_FRACTION,
  MENISCUS,
  PILL_Y,
  RHO,
  RUNGS,
  SIG,
  WIDTH_BANDS,
  TOP,
  layersFor,
  pathFor,
  solveShape,
  yOf,
} from "./grond-ladder.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const CSS = readFileSync(join(HERE, "..", "src", "app", "globals.css"), "utf8");
const SHELL = readFileSync(
  join(HERE, "..", "src", "components", "layout", "authenticated-layout.tsx"),
  "utf8",
);

/**
 * A6g · THE CURVE'S FOUR ALPHAS, TESTED ON CONTRAST RATHER THAN PERCENTAGE. They are read out of
 * the generator, so there is one place they can be wrong, and each ratio is COMPUTED against the
 * ground its theme actually paints: `--c-bg-base` in light, `--c-bg-elevated` in dark — the owner's
 * ruling of 11 September, not the `--c-bg-base` her table first assumed.
 *
 * THE TARGETS DIFFER PER THEME BY DESIGN, and that is the fact this holds: the dark alpha is LOWER
 * than the light one because on a lighter ground the same translucent ink reads harder. At 4.5%
 * dark measured 1.110 against light's 1.086; 3.6% put both on the same reading.
 *
 * Sage stood here for an afternoon at 1.318 and 2.463 and was pulled by the owner. The note in
 * grond-ladder.mjs records it, because her spec now carries values this tree deliberately does not.
 */
const CURVE = {
  lightFill: INK.light.fill,
  lightLine: INK.light.line,
  darkFill: INK.dark.fill,
  darkLine: INK.dark.line,
};

/**
 * Her B readings, per theme, and the margin a value rounded to three decimals can carry.
 *
 * LIGHT'S FILL DROPPED TO 1.054 ON 12 SEPTEMBER, and the drop is the meniscus rather than a
 * weakening. The reading here is the BODY alone — 2.8% — and three more layers stand on it: the
 * two washes gather the ink against the line, where the composite peaks at 9.8%. Averaged over the
 * band the ink is 3.9% where 4.5% used to lie flat, which is exactly what she said to expect:
 * "de meniscus is lichter dan het egale vlak… Dat is de behandeling en geen afwijking."
 *
 * THE TWO THEMES THEREFORE NO LONGER READ THE SAME, and that is temporary rather than a drift.
 * Dark keeps the flat 3.6% it was measured on until she answers the dark measurement — A6m below
 * fails if a dark band appears before then.
 */
const READINGS = {
  light: { fill: 1.054, line: 1.291 },
  /* DARK'S FILL DROPPED TO 1.052 ON 12 SEPTEMBER, EVENING, for the same reason light's did that
     afternoon — and this is the number that was wrong in between. The first build kept dark's body
     at the full 3.6% and tempered only the two bands; her ruling scales all three off the theme's
     own fill alpha, so the body is 0.622 x 3.6%. The two themes now read within two thousandths of
     each other again (1.054 and 1.052), which they did not while dark carried an unscaled body. */
  dark: { fill: 1.052, line: 1.297 },
};
const TOLERANCE = 0.01;

/** sRGB relative luminance, and the ratio of two of them. */
const lum = (rgb) => {
  const [r, g, b] = rgb.map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const over = (ink, alpha, ground) => ground.map((c, i) => alpha * ink[i] + (1 - alpha) * c);
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
/** `rgba(36,30,22,0.045)` -> [[36,30,22], 0.045] */
const parse = (s) => {
  const n = s.match(/[\d.]+/g).map(Number);
  return [n.slice(0, 3), n[3]];
};

const HER_PUBLISHED = {
  k: 12.75,
  u0: 0.575,
  bottom: 692,
  d:
    "M0.0,692.0 C18.3,691.9 73.3,691.7 110.0,691.1 C146.7,690.6 183.3,690.3 220.0,688.5 " +
    "C256.7,686.6 295.0,685.1 330.0,680.2 C365.0,675.2 398.3,670.0 430.0,658.9 " +
    "C461.7,647.7 491.7,633.7 520.0,613.3 C548.3,592.9 575.0,565.6 600.0,536.5 " +
    "C625.0,507.4 648.3,470.8 670.0,438.8 C691.7,406.8 710.0,374.6 730.0,344.6 " +
    "C750.0,314.5 770.8,283.0 790.0,258.4 C809.2,233.8 826.7,214.3 845.0,196.9 " +
    "C863.3,179.5 881.7,165.7 900.0,154.0 C918.3,142.2 936.7,133.8 955.0,126.3 " +
    "C973.3,118.9 990.8,114.1 1010.0,109.5 C1029.2,105.0 1048.3,101.8 1070.0,98.9 " +
    "C1091.7,96.1 1115.0,94.1 1140.0,92.5 C1165.0,90.8 1206.7,89.6 1220.0,89.0",
};

const failures = [];
const checked = [];

function must(id, what, condition) {
  checked.push(id);
  if (!condition) failures.push(`${id} — ${what}`);
}

// ── A1 · there is no passe-partout at all ─────────────────────────────────
/* HER OWN RETRACTION, 11 September, and it came out of our screenshot rather than her drawings:
   the content already stands in a centred column with ~170px gutters a side. There was a mat, six
   times wider than the 28px she laid over it — so the frame was a second, thinner border around
   one that already existed, and its rounded corner, the only real gain, sat 170px from the nearest
   card. Too far to make one shape with it. What separates this page from the old flat one is not a
   frame; it is the ground itself. */
must(
  "A1",
  "a passe-partout element survives — the ground runs from window edge to window edge and there " +
    "is nothing between the window and the content column",
  !/\.app-ground/.test(CSS) && !/app-ground/.test(SHELL),
);
must(
  "A1",
  "the page element does not carry the ground",
  /\n\s*body\s*\{[^}]*background:\s*var\(--grond-wash\)/s.test(CSS),
);
/* THE CURVE IS THE READER'S TO SWITCH ON — the owner, 13 September 2026, reversing the default of
   the day before. The resting page is the wash alone, and the curve joins it under an attribute
   the dashboard's dialog (and the no-flash script in `app/layout.tsx`) sets. Asserted as a rule of
   its own rather than folded into the one above: the base rule painting the curve would put it
   back on every fresh install, and a gate reading only "the page carries a ground" would not see
   the difference. */
must(
  "A1",
  'the curve is not the switched-on state — `body[data-grond="on"]` must paint ' +
    "`var(--grond-curve), var(--grond-wash)` and the base `body` rule must not",
  /\n\s*body\[data-grond="on"\]\s*\{\s*background:\s*var\(--grond-curve\), var\(--grond-wash\)/s.test(
    CSS,
  ) && !/\n\s*body\s*\{[^}]*background:\s*var\(--grond-curve\)/s.test(CSS),
);

// ── A2 · `--stil` is gone from the codebase ───────────────────────────────
must(
  "A2",
  "`--stil` is still defined or used — the whole #EFEBE2 -> #EAE5DB question lapsed with the " +
    "frame, and the surface list in tokens.css stays as it was",
  !/--stil\b/.test(CSS),
);

// ── A3 · the ground runs on when the window is narrow ─────────────────────
must(
  "A3",
  "something makes the ground conditional on width — nothing about it may change on a narrow " +
    "window except the column",
  !/@media[^{]*\{[^{]*\n\s*body\s*\{[^}]*background/s.test(CSS),
);

// ── A4 · the scrolling belongs to the document ────────────────────────────
must(
  "A4",
  "the page ground or the column can scroll on its own. It is not a frame that would collide with " +
    "it any more — it is §3: the curve reckons `fixed 0 <top>` from the top of the WINDOW, and an " +
    "inner scroller makes that number quietly untrue",
  !/\n\s*body\s*\{[^}]*overflow(-[xy])?:\s*(auto|scroll)/s.test(CSS) &&
    !/<main className="[^"]*overflow-y-auto/.test(SHELL),
);

// ── A4b · the light moved with the field that used to carry it ────────────
must(
  "A4b",
  "both of §2's gradients are not on the page element — deleting the raised field without moving " +
    "them takes the light away silently, and nobody can see that something is missing",
  /--grond-wash:[^;]*radial-gradient\(\s*120% 85% at 50% -14%/s.test(CSS) &&
    /--grond-wash:[^;]*radial-gradient\(\s*150% 95% at 50% 112%/s.test(CSS),
);

// ── A4c · the column stays a column ───────────────────────────────────────
/* Her new boundary line, and she says why it is there: it stops the frame coming back through the
   back door as a panel around the column. That was one of the variants she measured and dropped. */
const columnClasses = [...SHELL.matchAll(/"([^"]*max-w-\[1300px\][^"]*)"/g)].map((m) => m[1]);
must(
  "A4c",
  `the content column gives itself a surface, a border or a radius: ${columnClasses.join(" | ")}`,
  columnClasses.length > 0 &&
    columnClasses.every((c) => !/\b(bg-|border(\b|-[a-z])|rounded)/.test(c)),
);

// ── The curve: fixed geometry, literal colours, no data anywhere near it ───
must(
  "A5",
  "the generator no longer reproduces the path she published — everything below is measured " +
    "against it, so this is the assertion that keeps the other nine honest",
  pathFor(HER_PUBLISHED.k, HER_PUBLISHED.bottom, HER_PUBLISHED.u0) === HER_PUBLISHED.d,
);
must(
  "A5",
  "the curve is not a literal data-URI per theme — `var()` does not resolve inside an SVG " +
    "document, so one URI with a variable in it paints nothing",
  CSS.includes(CURVE.lightFill) &&
    CSS.includes(CURVE.lightLine) &&
    CSS.includes(CURVE.darkFill) &&
    CSS.includes(CURVE.darkLine),
);

/* A6 · EVERY RUNG IS THE FORMULA. Ten heights, two themes, and each one compared against what the
   generator returns for that height rather than against a remembered string. A rung typed by hand,
   or left behind when the ink moved, fails here. */
const flat = CSS.replace(/\s+/g, "");
const missing = [];
for (const band of WIDTH_BANDS) {
  for (const h of RUNGS) {
    for (const theme of ["light", "dark"]) {
      if (!flat.includes(layersFor(h, theme, band.pillX).replace(/\s+/g, ""))) {
        missing.push(`${band.from}px/${h}px/${theme}`);
      }
    }
  }
}
must("A6", `cells that are not the formula: ${missing.join(", ")}`, missing.length === 0);
must(
  "A6",
  "the stylesheet does not carry a media rung for every height in the ladder",
  RUNGS.filter((h) => h > RUNGS[0]).every((h) => CSS.includes(`min-height: ${h}px`)),
);
must(
  "A6",
  "the stylesheet does not carry a width band for every one the anchor needs",
  WIDTH_BANDS.filter((b) => b.from > 0).every((b) => CSS.includes(`min-width: ${b.from}px`)),
);

/* A6g · the four alphas, measured against the ground each theme paints. */
const GROUND = { light: [243, 240, 233], dark: [28, 34, 41] };
const offReading = [];
for (const theme of ["light", "dark"]) {
  for (const part of ["fill", "line"]) {
    const want = READINGS[theme][part];
    const [ink, alpha] = parse(INK[theme][part]);
    const got = ratio(over(ink, alpha, GROUND[theme]), GROUND[theme]);
    if (Math.abs(got - want) > TOLERANCE) {
      offReading.push(`${theme} ${part}: ${got.toFixed(3)} against ${want}`);
    }
  }
}
must(
  "A6g",
  `the curve does not read at the strength she measured — ${offReading.join(", ")}`,
  offReading.length === 0,
);

/* A6m · THE MENISCUS. */
/* THE MENISCUS IS A RATIO, NOT A PERCENTAGE — her ruling of 12 September, evening: "Een percentage
   overleeft geen kleurwissel; een verhouding wel." So what is asserted is the RELATION between the
   three layers and the theme's own fill alpha, in both themes, rather than four numbers per theme
   that happen to stand in the right proportion.

   The line is not in the ratio: it is the reference the peak is measured against, and it moved for
   neither theme. */
const HER_ALPHAS = Object.fromEntries(
  ["light", "dark"].map((theme) => [
    theme,
    {
      fill: MENISCUS.fill * GROUND_ALPHA[theme],
      wide: MENISCUS.wide * GROUND_ALPHA[theme],
      narrow: MENISCUS.narrow * GROUND_ALPHA[theme],
      line: parse(INK[theme].line)[1],
    },
  ]),
);
const wrongAlpha = [];
for (const theme of ["light", "dark"]) {
  for (const part of ["fill", "wide", "narrow"]) {
    const got = parse(INK[theme][part])[1];
    // Four decimals is what the generator writes, so that is the resolution to compare at.
    if (Math.abs(got - HER_ALPHAS[theme][part]) > 5e-5) {
      wrongAlpha.push(`${theme} ${part}: ${got} against ${HER_ALPHAS[theme][part].toFixed(4)}`);
    }
  }
}
must(
  "A6m",
  `the meniscus is not her ratio off the theme's own fill alpha — ${wrongAlpha.join(", ")}`,
  wrongAlpha.length === 0,
);
must(
  "A6m",
  `her three factors have moved: ${JSON.stringify(MENISCUS)}`,
  MENISCUS.fill === 0.622 && MENISCUS.wide === 0.933 && MENISCUS.narrow === 0.889,
);

/* AND THE ONE RELATION THAT MOVES. The three light layers composite against the line to 9.8%,
   which is 0.75x the line's own 13%. She is explicit that this ratio is the only thing that
   follows the line if the line ever changes — "anders verdwijnt de lijn in zijn eigen aanslag en
   leest de curve als een vervaagde rand in plaats van als een getrokken lijn".

   THE PEAK IS COMPUTED, NOT COPIED. A stroke of half-width w blurred with sigma reaches
   erf(w / (sigma * sqrt 2)) of its nominal alpha at its own centre, so the two bands arrive at the
   line at slightly under their stated strength and the composite lands on her 9.8% rather than on
   the 10.6% the three nominal alphas alone would give. Copying 9.8 here would assert a number
   against itself. */
const erf = (x) => {
  // Abramowitz & Stegun 7.1.26 — six digits, which is four more than this needs.
  const t = 1 / (1 + 0.3275911 * Math.abs(x));
  const y =
    1 -
    ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
      t *
      Math.exp(-x * x);
  return x >= 0 ? y : -y;
};
const atCentre = (halfWidth, sigma) => erf(halfWidth / (sigma * Math.SQRT2));
const peakOf = (a) =>
  1 - (1 - a.fill) * (1 - a.wide * atCentre(55, 26)) * (1 - a.narrow * atCentre(8, 6));
const peak = peakOf(HER_ALPHAS.light);
must(
  "A6m",
  `the wash against the line is ${(peak * 100).toFixed(1)}% — she measured 9.8%`,
  Math.abs(peak - 0.098) < 0.002,
);
/* HER CEILING OF 0.75 IS NOT ASSERTED HERE, AND THAT IS A FINDING RATHER THAN A GAP.
   The peak-to-line ratio is a property of the RASTER, and this file has no raster. `peakOf` is an
   erf model, and it agrees with the rendered layer in light (0.753 against a measured 0.754) and
   does NOT in dark (0.751 against a measured 0.822): dark's alphas are small enough that the 8-bit
   quantisation of every layer, before compositing and again after the blur, rounds the whole stack
   up by two steps. A gate that asserted 0.75 off this model would have passed a dark ground that
   measures 0.82 — the model would have been vouching for itself.
   So what is asserted here is what the model CAN carry — the relation between the layers, and that
   the wash never rises again on the way in — and the ratio is measured on the rendered layer and
   recorded at the foot of this file, with its date. That measurement is also the one that turned up
   a collision between two of her own rules, and it is with her. */
for (const theme of ["light", "dark"]) {
  const a = HER_ALPHAS[theme];
  must(
    "A6m",
    `${theme}: the modelled wash reaches the line itself, which no reading of her rules allows`,
    peakOf(a) < a.line,
  );
}

/* A6f · THE INFLECTION IS INSIDE THE PICTURE, in every window cell — her gate of 13 September.
 *
 * IT IS AN IDENTITY RATHER THAN A SEARCH, and that is what made her drop the question she had
 * asked. For `g(x) = (1 + v·e^(-a(x-c)))^(-1/v)`:
 *
 *     g'' = 0  <=>  v·e^(-a(x-c)) = v  <=>  x = c
 *
 * So the third parameter decides WHAT kind of curve it is and never where the bend sits: every cell
 * has exactly one inflection, and it is the solved `c`. A6e stops counting a phenomenon and reads a
 * parameter; this reads the same parameter and asks whether it is on screen.
 *
 * AND THERE IS NO BAND, deliberately. The measured spread today is 22%-87% in x and 16%-63% in y,
 * and a gate at "20-90 and 15-65" would be today's extremes with margin around them: it cannot fail
 * on anything that exists and will fail on a window size nobody has thought of. Her words, and they
 * are the 0.75 ceiling over again: "Binnen-of-buiten volgt uit de drie eisen en heeft geen gekozen
 * rand nodig."
 */
const offScreen = [];
for (const { from, pillX } of WIDTH_BANDS) {
  for (const h of RUNGS) {
    const bottom = Math.round(LEFT_FRACTION * h * 10) / 10;
    const P = solveShape(bottom, pillX);
    if (P === null) continue; // A6d already fails on an unsolvable cell; do not report it twice.
    const [, c] = P;
    const y = yOf(P, bottom, c);
    if (!(c > 0 && c < 1220 && y > TOP && y < bottom)) {
      offScreen.push(`${from}px/${h}px: x=${c.toFixed(1)}, y=${y.toFixed(1)}`);
    }
  }
}
must(
  "A6f",
  `the bend leaves the picture in ${offScreen.length} cell(s) — that cell reads as an arc where its ` +
    `neighbour reads as an S: ${offScreen.slice(0, 3).join(" · ")}`,
  offScreen.length === 0,
);

/* A6m · ""NEVER RISE AGAIN"" LIVES IN THE HARNESS NOW, not here — her ruling of 13 September.
   A model of the blur measures the formula rather than the drawing: the erf approximation agrees
   with the rendered layer in light (0.753 against 0.754) and not in dark (0.751 against 0.822),
   because dark's alphas are small enough that the raster rounds the stack up twice. So the test
   that is ABOUT the blur reads the layer, in `harness/design/grond-meniscus.mjs`, by hand — "een
   curve die twee keer per jaar verandert, hoort geen push tegen te houden". What stays here is the
   half that is arithmetic: the peak lies under the line. */

/* A6m · HER TWO TRAPS, both of which cut a straight line across the drawing and both of which look
   like a design mistake rather than a bug. She says we both walked into them. */
const light700 = layersFor(RUNGS[0], "light", WIDTH_BANDS[0].pillX);
const filterWindow = light700.match(/x='(-?\d+)' y='(-?\d+)' width='(\d+)' height='(\d+)'/);
must(
  "A6m",
  "trap 1 — the filter window does not clear 3 sigma on all four sides, so a blur of sigma 26 is " +
    "cut off 78px out: a straight edge along the bottom and a staircase down the right",
  Boolean(filterWindow) &&
    Number(filterWindow[1]) <= -78 &&
    Number(filterWindow[2]) <= -78 &&
    Number(filterWindow[3]) >= 1220 + 156 &&
    Number(filterWindow[4]) >= Number(light700.match(/viewBox='0 0 1220 (\d+)'/)[1]) + 156,
);
const drawn = Number(light700.match(/viewBox='0 0 1220 (\d+)'/)[1]);
must(
  "A6m",
  `trap 2 — the drawn layer is ${drawn}px for a ${RUNGS[0]}px band, so the wash under the left ` +
    "end is cut off along a horizontal exactly where the fill is thinnest",
  drawn === RUNGS[0] + 200 &&
    light700.includes(`100vw ${drawn}px no-repeat`) &&
    light700.includes(`fixed 0 ${drawn}px`),
);
must(
  "A6m",
  "trap 2, second half — the flat tint under the layer is not the body alpha, so a step in tone " +
    "appears on the seam",
  light700.includes(`linear-gradient(${INK.light.fill}, ${INK.light.fill})`),
);

/* A6m · THE BANDS ARE A STROKE OF THE LINE PATH, CLIPPED ON THE FILL — the construction itself,
   because no other one does what she describes. A vertical gradient follows the page instead of
   the curve, and a band with `non-scaling-stroke` would stop stretching with the fill it belongs
   to. Only the 1px line keeps its own. */
const bandStrokes = [...light700.matchAll(/stroke-width='(\d+)'([^/]*)/g)].map((m) => [
  Number(m[1]),
  m[2],
]);
must(
  "A6m",
  "the two bands are not strokes of the line path at 110 and 16, blurred and unscaled",
  bandStrokes.some(
    ([w, rest]) => w === 110 && rest.includes("b26") && !rest.includes("non-scaling"),
  ) &&
    bandStrokes.some(
      ([w, rest]) => w === 16 && rest.includes("b6") && !rest.includes("non-scaling"),
    ) &&
    bandStrokes.some(([w, rest]) => w === 1 && rest.includes("non-scaling-stroke")),
);
must(
  "A6m",
  "the bands are not clipped to the fill, so the wash spills outside the figure",
  light700.includes("clip-path='url(%23c)'") && light700.includes("%3CclipPath id='c'"),
);
must(
  "A6m",
  "a raw # survives in the data URI — the browser reads it as the URL's fragment and throws away " +
    "everything after it, leaving an empty layer and no error",
  !light700.slice(light700.indexOf("data:image/svg+xml,")).includes("#"),
);

/* DARK CARRIES THE SAME CONSTRUCTION, and this says so rather than trusting that one theme's layer
   implies the other's. It waited for her measurement — the assertion that held it back is in this
   file's history — and the owner answered the direction once he had seen light running. The
   measurement itself went back to her with the numbers above. */
const dark700 = layersFor(RUNGS[0], "dark", WIDTH_BANDS[0].pillX);
must(
  "A6m",
  "dark is not built the way light is — the two bands, the clip and both blurs have to be there, " +
    "or the two themes are two different pictures",
  dark700.includes("clip-path='url(%23c)'") &&
    dark700.includes("stroke-width='110'") &&
    dark700.includes("stroke-width='16'") &&
    dark700.includes("stdDeviation='26'") &&
    dark700.includes("stdDeviation='6'"),
);

/* A6d · AND BOTH OF HER ANCHORS HOLD ON EVERY RUNG. This is the claim the whole construction
   exists for, so it is computed rather than trusted: the shoulder lands on 89px and the pill
   crossing on 110px at every window height, while the left end stays at the foot of the window. */
const offBy = [];
for (const { from, pillX } of WIDTH_BANDS) {
  for (const h of RUNGS) {
    const bottom = Math.round(LEFT_FRACTION * h * 10) / 10;
    const P = solveShape(bottom, pillX);
    const label = `${from}/${h}`;
    if (P === null) {
      offBy.push(`${label}: no solution`);
      continue;
    }
    const avg = (bottom - TOP) / 1220;
    const slope = (x) => (yOf(P, bottom, x + 0.02) - yOf(P, bottom, x - 0.02)) / 0.04;
    /* THE SHOULDER AND THE LEFT END ARE PINNED BY THE NORMALISATION, so they are checked at 0.05px
     — they cannot drift without the arithmetic being wrong. The three the solver has to FIND are
     checked at 0.01, which is where Newton leaves them; a bisection tolerance here would let a
     half-converged run through. */
    if (Math.abs(yOf(P, bottom, 1220) - TOP) > 0.05) offBy.push(`${label}: shoulder`);
    if (Math.abs(yOf(P, bottom, 0) / h - 0.99) > 0.001) offBy.push(`${label}: left end`);
    if (Math.abs(yOf(P, bottom, pillX) - PILL_Y) > 0.01) offBy.push(`${label}: pill`);
    if (Math.abs(slope(0.05) + RHO * avg) > 0.01) offBy.push(`${label}: left angle`);
    if (Math.abs(slope(1220 - 0.05) + SIG * avg) > 0.01) offBy.push(`${label}: right angle`);
  }
}
must("A6d", `rungs where one of the five no longer holds: ${offBy.join(", ")}`, offBy.length === 0);
/* THE LEFT CORNER IS THE WHOLE POINT OF THE OWNER'S CURVE, so it gets an assertion that says so
   rather than only a residual: her logistic left the bottom-left at −0.001, which is the
   horizontal streak he struck. Anything under a tenth of the band's average slope is that streak
   coming back. */
const flattest = Math.min(
  ...RUNGS.map((h) => {
    const bottom = Math.round(LEFT_FRACTION * h * 10) / 10;
    const P = solveShape(bottom, WIDTH_BANDS[0].pillX);
    const slope = (yOf(P, bottom, 0.07) - yOf(P, bottom, 0.03)) / 0.04;
    return Math.abs(slope) / ((bottom - TOP) / 1220);
  }),
);
must(
  "A6d",
  `the curve leaves the bottom-left almost flat again (${flattest.toFixed(3)} of the average slope)`,
  flattest > 0.1,
);

// ── A7 · no layer on anything that measures ───────────────────────────────
/* EVERY RULE WHOSE SELECTOR NAMES A MEASURING SURFACE. Not "no background-image on a card" — the
   three `.card-tinted-*` rules have carried their own linear-gradient since long before this
   decision, and they are a card's own paint rather than a layer of the page under it. What A7
   forbids is THIS decision's layers landing on something that measures: the curve, the frame's
   ground, or a window-fixed attachment that would make a card move with the viewport. */
const measuring = [
  ...CSS.matchAll(/\n\s*((?:\.dark )?\.(?:card|track|lane|meter|cell)[^{]*)\{([^}]*)\}/g),
];
const groundOnAMeasuringSurface = measuring.filter(
  ([, , body]) =>
    body.includes("--grond-curve-top") ||
    body.includes("var(--grond)") ||
    /background-attachment:\s*fixed/.test(body) ||
    body.includes("data:image/svg+xml,%3Csvg"),
);
must(
  "A7",
  "a layer of this decision lands on a measuring surface — the curve runs BEHIND a card, a track, " +
    "a lane, a meter or a cell and never over one, because a layer on a measured surface moves a " +
    `measured contrast. Found on: ${groundOnAMeasuringSurface.map(([, sel]) => sel.trim()).join(", ")}`,
  groundOnAMeasuringSurface.length === 0,
);
const cardRules = measuring.map(([, , body]) => body);

// ── A8 · the sheet carries none of it ─────────────────────────────────────
must(
  "A8",
  "the sheet does not pin its own ground — it is paper, #FCFAF6, in both themes (TOETS-bouwer P1)",
  /\.report-paper,\s*\n\s*\.dark \.report-paper\s*\{/.test(CSS),
);
must(
  "A8",
  "nothing removes these three layers from print, and none of them may print — from the resting " +
    "page in either theme AND from the switched-on state, whose selector outranks a bare `body`",
  /@media print\s*\{\s*body,\s*\.dark body,\s*body\[data-grond="on"\]\s*\{\s*background:\s*none/s.test(
    CSS,
  ),
);

// ── A9 · the Zen rule on --stil is gone ───────────────────────────────────
must(
  "A9",
  "a `data-zen` rule still paints a ground — it did nothing at 1.045 contrast and the frame now " +
    "does what it was reaching for",
  !/data-zen/.test(CSS),
);

// A HARNESS THAT FINDS NOTHING PASSES EVERYTHING. Two of the tests above read a list out of the
// stylesheet, and an empty list satisfies `.every()` perfectly well.
must(
  "A7",
  "no measuring-surface rule was found at all, so A7 measured nothing",
  cardRules.length >= 3,
);

/* ── MEASURED ON THE RENDERED LAYER, 12 September 2026, evening ────────────────────────────────
   Drawn into a transparent canvas at 1220x900 and read out of the ALPHA channel, perpendicular to
   the curve at x=610 — so nothing is assumed about how it composites.

     theme    peak    line    peak/line   falls away monotonically to 220px
     light    9.80%   13.0%   0.754       yes
     dark     8.63%   10.5%   0.822       yes

   HER MONOTONE TEST PASSES IN BOTH, which is the one she asked for back: the narrow band forms no
   maximum of its own beside the line.

   AND HER CEILING DOES NOT HOLD IN DARK, at ink. Two of her own rules collide there and only there:
   "the three layers hang on the theme's fill alpha" and "the peak stays at or under 0.75x the line"
   cannot both be true of a ground whose line/fill is 2.889 rather than sage's 2.928, once the
   raster has rounded three small alphas up. Light lands at 0.754; dark at 0.822. Neither was tuned
   to close the gap — inventing agreement between two rules is how a spec stops being read — and
   both figures went back to her.
*/

if (failures.length) {
  console.error("[grond] FAILED:");
  for (const f of failures) console.error(`  · ${f}`);
  process.exit(1);
}

console.log(
  `[grond] OK — ${checked.length} assertions over ${new Set(checked).size} of her tests.\n` +
    `        The ladder: ${RUNGS.length} rungs, both themes, each one regenerated from the formula\n` +
    "        and compared — not a remembered string. Her own published path is reproduced\n" +
    "        character for character first, so the generator is measured against her drawing\n" +
    `        rather than against itself. Shoulder 89px, pill ${PILL_Y}px, left end at 99% of the\n` +
    "        window, plus both corner angles: computed at every rung, exact at every one.",
);
