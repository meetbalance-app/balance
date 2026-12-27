/**
 * The ground's curve, solved per window height — the ten rungs of her S.
 *
 * HER TWO INVARIANTS CANNOT BOTH BE PIXELS IN ONE PATH, and that is the whole reason this file
 * exists. The shoulder has to end 12px under the sticky bar (89px, fixed) and the figure has to
 * leave the left edge near the foot of the WINDOW (a fraction). A single fixed-size band pins the
 * first and lets the second drift: measured on the running board, the curve left the left edge at
 * 99% of a 700px window, 66% of a 1042px one and 48% at 1440.
 *
 * THE WAY OUT IS THAT THE SHAPE IS THE FREE VARIABLE, not the anchors. Her figure is one logistic
 * S with two parameters. Fix `u0` at 0.59, pin both ends by the normalisation, and one unknown and
 * one equation are left: find `k` such that the curve passes the Zen pill's lower edge at 110px.
 * The function is monotone in `k`, so there is exactly one solution per window height — and all
 * three readings land exactly, at every height.
 *
 * `k` drifts slowly and monotonically (13.640 at 700px to 18.349 at 1800px), so this does not have
 * to be solved live: ten rungs of 100px carry it. Worst error inside a rung, using the rung below:
 * 3.4px on the pill crossing, against a pill 23px tall.
 *
 * THE PATH ITSELF IS HERS, NOT A LOOKALIKE. `pathFor` is her construction — seventeen samples of
 * the normalised logistic, laid down as a uniform Catmull-Rom with the endpoints doubled, C1 and
 * with one inflexion. Fed her own parameters (k 12.75, u0 0.575, top 89, bottom 692) it returns the
 * path she published, character for character. `scripts/check-grond.mjs` asserts that, so a change
 * to this generator that drifts away from her drawing fails before it can reach a screen.
 */

/** The seventeen abscissae she samples, and the viewBox is 1220 wide. */
const XS = [0, 110, 220, 330, 430, 520, 600, 670, 730, 790, 845, 900, 955, 1010, 1070, 1140, 1220];

/** Her anchors, MODULE-PRIVATE since 12 September 2026: nothing outside this file reads them
 *  any more, because the ladder stopped using her shape. They feed `pathFor`, which exists so the
 *  gate can prove the builder still reproduces her drawing.
 *  What is left of them is the shoulder — 12px under a 77px bar — which both shapes share. Her
 *  pill anchor (1008, 110) and the bisection that solved `k` for it went with the shape: the
 *  heritage assertion passes `k` in by hand, so nothing ever had to solve for it again. */
export const TOP = 89;
const U0 = 0.59;
/** The left end sits at 99% of the band, so one per cent of air is left under it.
 *  Exported because `check-grond.mjs` has to solve the same cells to check them, and it was
 *  carrying the 0.99 as a literal in two places — a second copy of a decision. */
export const LEFT_FRACTION = 0.99;

const logistic = (k, u0) => {
  const g = (u) => 1 / (1 + Math.exp(-k * (u - u0)));
  const [g0, g1] = [g(0), g(1)];
  return (u) => (g(u) - g0) / (g1 - g0);
};

/** y at x, for a curve running from TOP at the right to `bottom` at the left. */
function yFor(k, bottom, x, u0 = U0) {
  return TOP + (bottom - TOP) * (1 - logistic(k, u0)(x / 1220));
}

/**
 * Uniform Catmull-Rom through the samples, endpoints doubled — her construction exactly.
 *
 * THE BUILDER IS HERS AND THE SHAPE IS NOT, since 12 September 2026, and the split is deliberate.
 * What gives the ground its character is this: seventeen samples, laid down C1 with one inflexion,
 * printed to one decimal. `pathFor` still feeds it her logistic and still returns the path she
 * published, character for character — `check-grond.mjs` asserts that, and it is what keeps the
 * builder honest. What the LADDER feeds it is the owner's curve (see `solveShape`), because he
 * replaced the shape after seeing hers run: *"hij moet heel soepel en mooi verlopen … linksonder
 * geen horizontale streep maar met een hoek eruit."*
 */
function pathOf(yAt) {
  const p = XS.map((x) => [x, yAt(x)]);
  const at = (i) => p[Math.max(0, Math.min(p.length - 1, i))];
  const f = (n) => n.toFixed(1);
  let d = `M${f(p[0][0])},${f(p[0][1])}`;
  for (let i = 0; i < p.length - 1; i += 1) {
    const [p0, p1, p2, p3] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += ` C${f(c1[0])},${f(c1[1])} ${f(c2[0])},${f(c2[1])} ${f(p2[0])},${f(p2[1])}`;
  }
  return d;
}

/** Her logistic, through her builder — the heritage path, and the only caller is the gate. */
export function pathFor(k, bottom, u0 = U0) {
  return pathOf((x) => yFor(k, bottom, x, u0));
}

/* ── THE OWNER'S CURVE, 12 September 2026 ─────────────────────────────────────────────────────
 *
 * HER LOGISTIC HAD ONE TAIL TOO MANY. A logistic is symmetric in its flatness: pinned to the
 * shoulder at the top right, it arrives at the left edge with a slope of −0.001 in viewBox units,
 * which on a 1040px window is a horizontal streak across the bottom-left third of the screen. That
 * is the thing he struck: *"hij moet linksonder geen horizontale streep hebben maar met een hoek
 * eruit komen."* And he moved the other end onto the Zen pill rather than 26px above it.
 *
 * A LOGISTIC CANNOT DO IT, and that is a fact about the family rather than about the fitting: it
 * has exactly two free parameters, so two anchors use them up and the third property — how flat
 * each END is — is whatever falls out. Built with the pill and the left angle as the two
 * constraints, it comes out nearly straight and arrives at the top right still climbing at −0.278.
 *
 * SO THE FAMILY GAINS ITS THIRD PARAMETER. The Richards curve, g(x) = (1 + v·e^(−a(x−c)))^(−1/v),
 * is the logistic with its two tails free to differ — v = 1 IS the logistic. Three parameters, and
 * now three things can be asked of it at once:
 *
 *     the pill      y(pillX)  = PILL_Y          it passes behind the Zen capsule
 *     the left      y'(0)     = −RHO · average  it leaves the bottom-left at an angle
 *     the right     y'(1220)  = −SIG · average  it still slides flat under the header
 *
 * Both slopes are stated as a FRACTION of the band's own average slope rather than in pixels,
 * which is what makes one set of numbers serve every window height: a taller window has a steeper
 * average, and the corner angle grows with it instead of flattening out.
 *
 * Solved by Newton on the three residuals, which lands them at machine precision at every rung —
 * a far stronger claim than the single bisection it replaces, and `check-grond.mjs` re-computes
 * all three rather than trusting them.
 */

/**
 * THE CAPSULE DOES NOT SIT AT A FIXED FRACTION OF THE WINDOW, and that is what the first attempt
 * got wrong. The band is painted `100% x Hpx`, so a viewBox x is a fraction of the WINDOW — but
 * the Zen capsule is flush to the right edge of a container that is `max-width: 1300px` and
 * centred, so as the window widens past 1352 the capsule stops moving and the window keeps going.
 * In the curve's own units it slides from 1145 at 1280px wide to 882 at 2560.
 *
 * Measured on the running board at 1800x1042 with the single anchor at 1074: the curve crossed the
 * capsule's left edge 40px BELOW it and only met it near the right edge — which is exactly what he
 * reported, and what my own path sampling had missed by comparing a viewBox x against a viewport x.
 *
 * So the anchor takes width rungs — SEVEN of them, covering 1100 to 4200. They are the fewest
 * that keep the crossing inside the capsule at every width in between, found by sweeping the width
 * and intersecting the capsule's own span.
 *
 * IT WAS FOUR AND THAT WAS NOT ENOUGH, which his own console told me: his window is 3840 CSS px
 * wide, where the capsule sits at 783..817 in these units and the widest band anchored at 906 —
 * outside it. A ladder that stops before the screen it is looked at on is a ladder with a missing
 * rung, and the four covered to 2600 because that is where I stopped sweeping, not because
 * anything ends there.
 */
export const WIDTH_BANDS = [
  { from: 0, pillX: 1101 },
  { from: 1616, pillX: 1021 },
  { from: 1932, pillX: 954 },
  { from: 2312, pillX: 897 },
  { from: 2764, pillX: 850 },
  { from: 3304, pillX: 811 },
  { from: 3948, pillX: 788 },
];

/** Where the crossing sits inside the capsule (it spans 125..160), and the two corner angles. */
export const PILL_Y = 130;
/**
 * RHO IS THE SHAPE, AND IT IS A TRADE WITH ITSELF. The corner and the S are one quantity seen
 * twice: the flatter the exit, the steeper the middle has to be to cover the same drop. Measured
 * at the steepest point, against the curve's own chord, on a 1042px window:
 *
 *     RHO   bend    exit angle on screen at 1800px wide
 *     0.55  1.74x   14.5    <- the first build; he called it "bijna een rechte schuine lijn"
 *     0.25  2.44x    7.5
 *     0.12  2.95x    3.6    <- here
 *     0.04  3.60x    1.2
 *
 * Her logistic sat at 2.48x with an exit of 0.04 degrees — which is the horizontal streak he
 * struck, and also where its S came from. 0.12 buys a fifth more bend than hers while still
 * leaving the bottom-left ninety times steeper than she did.
 */
export const RHO = 0.12;
export const SIG = 0.015;

const richards = (a, c, v) => {
  const g = (x) => Math.pow(1 + v * Math.exp(-a * (x - c)), -1 / v);
  const [g0, g1] = [g(0), g(1220)];
  return (x) => (g(x) - g0) / (g1 - g0);
};

/** y at x for the owner's curve, given its three parameters. */
export function yOf(P, bottom, x) {
  return TOP + (bottom - TOP) * (1 - richards(P[0], P[1], P[2])(x));
}
const slopeOf = (P, bottom, x) => (yOf(P, bottom, x + 0.02) - yOf(P, bottom, x - 0.02)) / 0.04;

/**
 * The one (a, c, v) that satisfies all three at this band height.
 *
 * Newton with a numerical Jacobian and a halving line search. The start is a shape in the right
 * neighbourhood rather than a guess at the answer; from there it converges in a few dozen steps at
 * every rung, and the gate re-measures the three residuals rather than believing this returned.
 */
export function solveShape(bottom, pillX) {
  const avg = (bottom - TOP) / 1220;
  const residuals = (P) => [
    yOf(P, bottom, pillX) - PILL_Y,
    slopeOf(P, bottom, 0.05) + RHO * avg,
    slopeOf(P, bottom, 1220 - 0.05) + SIG * avg,
  ];
  /* SEVERAL STARTS, KEEP THE BEST — measured rather than added defensively: from the single start
     this had, two of the forty cells (the tallest band at the narrowest width, and the shortest at
     the widest) stalled in a flat corner of the residual surface and came back with the pill 30px
     out. Newton finds the one solution from anywhere near it; "near it" is what varies across a
     grid this wide. */
  let best = null;
  for (const seed of SEEDS) {
    const found = newton(seed, residuals);
    /* A SEED CAN DIE RATHER THAN CONVERGE. Newton gives up on a singular Jacobian, which is a flat
       corner of this surface and not a statement about the problem — the next seed reaches the
       same solution from somewhere else. Reading the residual of a null was how a seventh width
       band turned a solvable cell into a crash. */
    if (found === null) continue;
    const worst = Math.max(...residuals(found).map(Math.abs));
    if (best === null || worst < best.worst) best = { P: found, worst };
    if (best.worst < 1e-10) break;
  }
  return best === null ? null : best.P;
}

const SEEDS = [
  [0.006, 610, 0.5],
  [0.012, 800, 2],
  [0.03, 950, 20],
  [0.05, 1050, 60],
  [0.02, 700, 0.2],
];

function newton(seed, residuals) {
  let P = [...seed];
  for (let step = 0; step < 400; step += 1) {
    const r = residuals(P);
    if (Math.max(...r.map(Math.abs)) < 1e-10) break;
    const M = [[], [], []];
    for (let j = 0; j < 3; j += 1) {
      const h = Math.abs(P[j]) * 1e-6 + 1e-9;
      const Q = [...P];
      Q[j] += h;
      const rq = residuals(Q);
      for (let i = 0; i < 3; i += 1) M[i][j] = (rq[i] - r[i]) / h;
    }
    for (let i = 0; i < 3; i += 1) M[i].push(-r[i]);
    for (let col = 0; col < 3; col += 1) {
      let piv = col;
      for (let i = col + 1; i < 3; i += 1) if (Math.abs(M[i][col]) > Math.abs(M[piv][col])) piv = i;
      [M[col], M[piv]] = [M[piv], M[col]];
      if (Math.abs(M[col][col]) < 1e-18) return null;
      for (let i = 0; i < 3; i += 1) {
        if (i === col) continue;
        const f = M[i][col] / M[col][col];
        for (let j = col; j < 4; j += 1) M[i][j] -= f * M[col][j];
      }
    }
    const delta = [M[0][3] / M[0][0], M[1][3] / M[1][1], M[2][3] / M[2][2]];
    let damp = 1;
    let moved = false;
    for (let t = 0; t < 40; t += 1) {
      const N = [P[0] + damp * delta[0], P[1] + damp * delta[1], P[2] + damp * delta[2]];
      if (
        N[0] > 0 &&
        N[2] > 1e-4 &&
        Math.max(...residuals(N).map(Math.abs)) < Math.max(...r.map(Math.abs))
      ) {
        P = N;
        moved = true;
        break;
      }
      damp /= 2;
    }
    if (!moved) break;
  }
  return P;
}

/** The rungs, in px of window height. Ten of them, 700 through 1600. */
export const RUNGS = [700, 800, 900, 1000, 1100, 1200, 1300, 1400, 1500, 1600];

/** Her four colours, by theme. A data-URI SVG is its own document: `var()` does not resolve in it. */
/**
 * THE CURVE'S FOUR ALPHAS, and they are ink rather than sage because the owner pulled sage after
 * seeing it.
 *
 * SAGE WAS BUILT, MEASURED AND REMOVED on 12 September, all in one afternoon. Her decision put the
 * ink at #4A5F45 / #9DB395 and the readings at 1.318 for the fill and 2.463 for the line — more
 * than twice the strength of what stands here, which turned the ground into an element on the
 * page. It measured exactly as she said it would; the owner looked at it and said no. Recorded
 * rather than deleted, because SPEC/grond.md §3 now carries the sage values and this tree does
 * not: if the two are compared later, this is why they differ, and the answer is not that a build
 * went wrong.
 *
 * What stands is her B re-measurement: the readings are 1.089 and 1.291 in light, 1.086 and 1.297
 * in dark, measured against the ground each theme actually paints. `check-grond.mjs` computes all
 * four rather than matching strings, so a change to any alpha has to say what it reads.
 */
export const GROUND_ALPHA = { light: 0.045, dark: 0.036 };

/**
 * HER MENISCUS IS A RATIO, NOT A PERCENTAGE — her ruling of 12 September, evening, and the reason
 * is one sentence: "Een percentage overleeft geen kleurwissel; een verhouding wel."
 *
 * The three factors are her own study numbers divided by the 4.5% they were measured against:
 * 2.8/4.5, 4.2/4.5, 4.0/4.5. So light is unchanged to the third decimal and the relation is now
 * written down instead of four literals that happen to stand in the right proportion.
 *
 * AND DARK MOVES, because it was not scaled. The first build kept dark's body at the full 3.6% and
 * tempered only the two bands to hold her peak ratio; her rule scales all three off the theme's own
 * fill alpha, so the body drops to 0.622 x 3.6%. Both readings of "keep the peak under 0.75x the
 * line" land in the same place; hers also takes the average ink down in dark the way it does in
 * light, which is what the treatment IS.
 */
export const MENISCUS = { fill: 0.622, wide: 0.933, narrow: 0.889 };

/** Four decimals, trailing zeros gone — `rgba(…,0.0224)` rather than `rgba(…,0.02240)`. */
const alpha = (value) => String(Math.round(value * 1e4) / 1e4);

/**
 * THE CURVE'S FOUR ALPHAS, and they are ink rather than sage because the owner pulled sage after
 * seeing it.
 *
 * SAGE WAS BUILT, MEASURED AND REMOVED on 12 September, all in one afternoon. Her decision put the
 * ink at #4A5F45 / #9DB395 and the readings at 1.318 for the fill and 2.463 for the line — more
 * than twice the strength of what stands here, which turned the ground into an element on the
 * page. It measured exactly as she said it would; the owner looked at it and said no.
 *
 * AND HER ANSWER OF THAT EVENING REBUILT §3 ON SAGE AGAIN, because nobody had told her it was
 * pulled: her table gives a fill alpha of 19.4% light and 14.6% dark. The owner's answer on
 * 12 September, asked directly: ink. So the FACTORS above are hers and the alphas they hang on are
 * ours, which is exactly what a ratio is for.
 *
 * What stands is her B re-measurement of the flat fill: 1.089 and 1.291 in light, 1.086 and 1.297
 * in dark, measured against the ground each theme actually paints. `check-grond.mjs` computes them
 * rather than matching strings, so a change to any alpha has to say what it reads.
 */
export const INK = {
  light: {
    fill: `rgba(36,30,22,${alpha(MENISCUS.fill * GROUND_ALPHA.light)})`,
    wide: `rgba(36,30,22,${alpha(MENISCUS.wide * GROUND_ALPHA.light)})`,
    narrow: `rgba(36,30,22,${alpha(MENISCUS.narrow * GROUND_ALPHA.light)})`,
    line: "rgba(36,30,22,0.13)",
  },
  dark: {
    fill: `rgba(220,216,204,${alpha(MENISCUS.fill * GROUND_ALPHA.dark)})`,
    wide: `rgba(220,216,204,${alpha(MENISCUS.wide * GROUND_ALPHA.dark)})`,
    narrow: `rgba(220,216,204,${alpha(MENISCUS.narrow * GROUND_ALPHA.dark)})`,
    line: "rgba(220,216,204,0.105)",
  },
};

/**
 * THE RUNOUT UNDER THE BAND, and it is 200px for a reason she names: at x=0 the curve sits at 99%
 * of the band, and a stroke 110 wide blurred at sigma 26 carries roughly 133px further down. A
 * layer that stops at the band height cuts that off along a dead-straight horizontal — "precies
 * waar de vulling het dunst is", which reads as a design mistake rather than as a bug. So the
 * drawn layer is the band plus this, the path closes on the new bottom edge, and the flat tint
 * underneath starts there too. Change the band and this moves with it, in both places at once.
 */
const RUNOUT = 200;

/** Minimum margin a Gaussian needs around its shape before the filter window clips it: 3 sigma,
 *  78px for sigma 26. 160 is that with room to spare and costs nothing, because the clip removes
 *  whatever falls outside the fill anyway. */
const FILTER_MARGIN = 160;
/**
 * The layers for one rung — her meniscus of 12 September 2026.
 *
 * FOUR LAYERS WHERE THERE WERE TWO, and the whole point is that the ink stops being spread evenly
 * over the fill and gathers against the line instead: "de inkt loopt aan tegen de lijn en dooft
 * naar binnen uit". Same ink, same shape, same line — only the distribution changes.
 *
 *   the body    the filled path                              2.8%
 *   the wide    the LINE path stroked 110 wide, blurred s26   4.2%, clipped to the fill
 *   the narrow  the same, 16 wide, blurred s6                 4.0%, clipped to the fill
 *   the line    unchanged                                    13%
 *
 * BOTH BANDS ARE A STROKE OF THE LINE PATH, CLIPPED ON THE FILL, and no other construction will
 * do. A vertical gradient follows the page rather than the curve; a stroke follows the shape, and
 * the clip throws away the half that falls outside the fill, so what is left is a wash running
 * ALONG the figure. The bands take no `vector-effect`: they belong to the fill and must stretch
 * with it. Only the 1px line keeps its own.
 *
 * THE ALPHAS ARE HERS, ABSOLUTELY, not as a factor of anything: "Bouw deze getallen, en het
 * resultaat is pixel voor pixel het paneel dat is goedgekeurd." Their one relation is the peak —
 * the three light layers composite to 9.8% against the line, which is 0.75x the line's own 13%.
 * That ratio is the only thing that moves if the line ever changes, and it has to move, or the
 * line disappears into its own wash and the curve reads as a blurred edge instead of a drawn line.
 *
 * AND THE AVERAGE GOES DOWN, which is the treatment and not a fault: 3.9% where 4.5% used to lie
 * flat. The lower half of the band, where the cards stand, gets quieter.
 */
export function layersFor(h, theme, pillX) {
  const bottom = Math.round(LEFT_FRACTION * h * 10) / 10;
  const P = solveShape(bottom, pillX);
  const d = pathOf((x) => yOf(P, bottom, x));
  const ink = INK[theme];
  /* The drawn layer runs past the band so the blur has somewhere to go; the path closes on THAT
     edge, not on the band's. */
  const H = h + RUNOUT;
  const win = {
    x: -FILTER_MARGIN,
    y: -FILTER_MARGIN,
    w: 1220 + 2 * FILTER_MARGIN,
    h: H + 2 * FILTER_MARGIN,
  };
  /* `%23` FOR EVERY `#`, INCLUDING THE FRAGMENT REFERENCES. A data URI is a URL, so the first raw
     `#` starts its fragment and the browser throws away everything after it — an empty layer, and
     no error anywhere. Her note says the internal `href="#id"` references need no encoding; they
     are encoded anyway, because the cost is three characters and the failure is silent. */
  const blur = (id, sigma) =>
    `%3Cfilter id='${id}' filterUnits='userSpaceOnUse' x='${win.x}' y='${win.y}' ` +
    `width='${win.w}' height='${win.h}'%3E%3CfeGaussianBlur stdDeviation='${sigma}'/%3E%3C/filter%3E`;
  const band = (stroke, width, filter) =>
    `%3Cuse href='%23l' fill='none' stroke='${stroke}' stroke-width='${width}' filter='url(%23${filter})'/%3E`;
  const bands = ink.wide
    ? `%3Cg clip-path='url(%23c)'%3E${band(ink.wide, 110, "b26")}${band(ink.narrow, 16, "b6")}%3C/g%3E`
    : "";
  const defs =
    `%3Cdefs%3E%3Cpath id='l' d='${d}'/%3E%3Cpath id='v' d='${d} L1220,${H} L0,${H} Z'/%3E` +
    (bands
      ? `%3CclipPath id='c'%3E%3Cuse href='%23v'/%3E%3C/clipPath%3E${blur("b26", 26)}${blur("b6", 6)}`
      : "") +
    `%3C/defs%3E`;
  const svg =
    `%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1220 ${H}' preserveAspectRatio='none'%3E` +
    defs +
    `%3Cuse href='%23v' fill='${ink.fill}'/%3E` +
    bands +
    `%3Cuse href='%23l' fill='none' stroke='${ink.line}' stroke-width='1' vector-effect='non-scaling-stroke'/%3E` +
    `%3C/svg%3E`;
  /* `100vw` RATHER THAN `100%`, and it is the background half of the owner's shifting page.
     A `fixed` background is sized against the VIEWPORT, and the viewport's width is measured
     without the scrollbar — so the moment a modal hides the overflow, the area grows by the bar's
     ten pixels and a `100%` curve stretches to match. He could see it happen: *"ik zie dan de
     scrollbar verdwijnen op de geblurede achtergrond."*
     `vw` includes the scrollbar and therefore does not move when it goes. While the bar is there
     the layer is ten pixels wider than the area and the overflow is clipped, which is invisible;
     the curve's own anchors are unaffected, because they are fractions of the same width. */
  /* AND THE TINT UNDER IT IS THE BODY, not the old flat value. Put the old one back and a step
     appears exactly on the seam, because the two no longer meet at the same alpha. */
  return (
    `url("data:image/svg+xml,${svg}") fixed 0 0 / 100vw ${H}px no-repeat, ` +
    `linear-gradient(${ink.fill}, ${ink.fill}) fixed 0 ${H}px / 100vw max(0px, calc(100vh - ${H}px)) no-repeat`
  );
}
