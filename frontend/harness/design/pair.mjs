/**
 * Pairing EVERY element of a card, not seven named parts of it.
 *
 * The seven-part model was honest about what it compared and dishonest by omission about what it
 * did not: measured, it reached 85 of 1631 painted elements on the dashboard — 5.2% — and its
 * "no open findings" was therefore a statement about the probe rather than about the screen.
 * Transacties has 429 elements and four of them were compared.
 *
 * The two documents share no markup, so pairing has to come from what a reader sees: WHERE a
 * thing sits inside its card, WHAT KIND of thing it is, and HOW BIG it is. Elements are matched
 * greedily on that cost, cheapest pair first, and anything left over on either side is a finding
 * in its own right — an element one document paints and the other does not is the single most
 * visible difference there is.
 *
 * Deliberately NOT matched on text: the two sides carry different data, so text equality would
 * pair the wrong things and text inequality would report every figure as a defect.
 */

/** text · icon · box — the three things a reader distinguishes without reading. */
function kindOf(row) {
  if (row.icon) return "icon";
  if (row.text) return "text";
  return "box";
}

const num = (v) => {
  const n = parseFloat(v);
  return Number.isNaN(n) ? null : n;
};

/**
 * How wrong a pairing would be, in pixels-equivalent.
 *
 * Position identifies an element to the eye, so it dominates — but position ALONE pairs the wrong
 * things whenever the two cards are vertically offset, and they always are: her answer block sat
 * 23px higher than ours, so her reading line paired with our figure and the run reported fifty
 * cards using the wrong typeface. Two corrections, and each fixes a different half of that:
 *
 *  - TYPE SIZE is part of the cost. A 30px figure and an 11.5px sentence are not the same thing at
 *    any distance, and font-size is the cheapest signal that says so. The trade this makes is
 *    deliberate and worth stating: a few px of genuine size difference still pairs (and is then
 *    reported), while a wholesale wrong size stops pairing and is reported as unpaired instead.
 *  - The caller subtracts the MEDIAN offset between the two cards before matching (see
 *    `alignedRows`), so a card that simply starts lower does not re-pair its whole contents.
 */
function cost(a, b) {
  const dx = Math.abs(a.rx - b.rx);
  const dy = Math.abs(a.ry - b.ry);
  const dw = Math.abs(a.w - b.w);
  const dh = Math.abs(a.h - b.h);

  /**
   * THE SAME BOX IS THE SAME ELEMENT, whatever its DOM shape.
   *
   * Measured: 31 of her 412 unpaired elements had an unpaired one of ours within 8px of x and a
   * width inside 15% — the same block, reported twice as "only hers" and "only ours". Two causes,
   * both nesting rather than design:
   *
   *  - `kindOf` calls an element TEXT when it holds a text node directly and BOX when the text
   *    sits in a child span. Her hand-written prototype nests one level less than React does, so
   *    the same visible line is "text" on her side and "box" on ours — and a 400-point penalty
   *    then puts it past MAX_COST and blocks it outright.
   *  - The same for ICON: her `<div>` holds the `<svg>` inline, ours wraps it, so her block reads
   *    as an icon and our identical block as a plain box (`Prognose icoon 391.7x66` against our
   *    `vlak 392x55`).
   *
   * So when the two boxes agree geometrically the kind penalty is dropped: at the same x, within
   * one line vertically, within 6% of width and 25% of height, "text against box" is a wrapper
   * and not a different thing. Where the geometry does NOT agree the full penalty stands, which
   * is what keeps a 30px figure from pairing with an 11.5px sentence.
   */
  const wMax = Math.max(a.w, b.w, 1);
  const hMax = Math.max(a.h, b.h, 1);
  const sameBox = dx <= 4 && dy <= 24 && dw / wMax <= 0.06 && dh / hMax <= 0.25;
  /* A TIE-BREAK, NOT AN ERASURE — and the difference was worth 34 findings and every card title.
     `|| sameBox ? 0` made an identical box wipe the kind penalty out completely, so a wrapper
     whose box coincides with a text run OUTBID the text run itself. On six cards the head
     wrapper won her title, and our real <h3> was then reported as "only ours" at the identical
     coordinate — with all five properties (`ff`, `fw`, `fs`, `ls`, `gapStyle`) read off the
     wrapper's INHERITED type instead of the heading's declared type. That is the phantom-typeface
     class the comments above were written to kill, arriving through the fix for it.

     40 is measured, not chosen. Swept against the whole board: 0 leaves 42 cross-kind pairs and
     6 orphaned titles; 12 leaves 36 and 5 (so the weight originally proposed fixes one card);
     40 leaves 8 and 0, with the paired count going UP; 90 leaves none but breaks the case this
     exemption exists for — her `icoon 391.7x66` stops pairing with our `vlak 392x55` and is
     reported as an orphan. Loudest band across the sweep: 63 / 58 / 52 / 46. */
  const kind = kindOf(a) === kindOf(b) ? 0 : sameBox ? 40 : 400;

  /**
   * A SIZE GATE ON THE BOX, not only on the type.
   *
   * The size terms are weighted 0.35, so two boxes of the SAME kind at the same position pair
   * however differently sized they are: a 27x27 icon tile against a 234x20 row costs 75 and
   * lands inside MAX_COST. Measured, 61 pairs came out that way, each one then reporting six or
   * seven property differences for two things that share nothing. The type-size gate above never
   * caught them because neither box carries text of its own.
   *
   * Three times in either dimension, and the `sameBox` path is exempt because it has already
   * proved a much tighter agreement.
   */
  if (!sameBox) {
    const wRatio = wMax / Math.max(Math.min(a.w, b.w), 1);
    const hRatio = hMax / Math.max(Math.min(a.h, b.h), 1);
    if (wRatio > 3 || hRatio > 3) return Infinity;
  }
  const fa = num(a.fs);
  const fb = num(b.fs);
  if (fa && fb) {
    /* A HARD GATE, not a penalty. Type size is what tells a reader a figure from a sentence, and
       no amount of proximity should let the two pair: her 30px answer sitting 12px from our
       11.5px reading line is still not the same thing, and every phantom typeface finding this
       harness produced came from exactly that pairing. The gate is a RATIO rather than a
       difference so it scales — 30 against 11.5 is 2.6x and blocked, 11.5 against 13 is 1.13x and
       allowed, which keeps genuine size differences reportable up to a third. Past that the two
       elements are reported unpaired, and unpaired is the truer answer. */
    const ratio = Math.max(fa, fb) / Math.min(fa, fb);
    if (ratio > 1.35) return Infinity;
  }
  /* AND A SECOND HARD GATE: no element may pair with one on a different ROW. Everything left over
     after the size gate was a list — her fourth savings row against our fifth, her amount against
     our name — because a list's rows are the same size and the same kind, and only their distance
     tells them apart. Sixteen pixels is under one row of this design, so a row that genuinely
     drifted a little still pairs and a row that is a different row cannot. What does not pair is
     reported as unpaired on both sides, which is what a list with a different number of rows
     actually is. */
  /* The row gate, with the one exception the measurement asked for: a block that is the same
     width at the same x, one line lower, is the same block. Sixteen pixels is under one row of
     this design and stays the rule for anything that is NOT geometrically identical — a list's
     rows are the same size and kind, and only their distance tells them apart. */
  if (dy > (sameBox ? 24 : 16)) return Infinity;
  const type = fa !== null && fb !== null ? Math.abs(fa - fb) * 3 : 0;
  return dy * 1.6 + dx + (dw + dh) * 0.35 + kind + type;
}

/**
 * Cancel the systematic vertical offset between two cards before pairing them.
 *
 * The median is the right statistic here rather than the mean: a card with one extra line at the
 * top has half its rows offset by that line's height and the other half not, and a mean would
 * split the difference and mis-pair both halves. Applied to the PAIRING coordinates only — the
 * reported positions and the `gap-above` findings stay on the true ones, because a card whose
 * content really does sit lower is a finding and not a nuisance.
 */
/**
 * How far the two cards' contents sit apart, as a single number — REPORTED, never corrected.
 *
 * An earlier version subtracted this before matching, to cancel the drift a slightly taller head
 * causes. It cancelled far more than that: with the offset removed, her fourth savings row paired
 * with our fifth and eighteen cards were reported using the wrong typeface. Measured both ways —
 * shifting bought 147 more pairs and eleven phantom findings, and a phantom costs more than a
 * pair. So the offset is a finding of its own and the pairing works on true positions.
 */
export function medianOffset(refRows, appRows) {
  if (!refRows.length || !appRows.length) return 0;
  const mid = (xs) => {
    const s = [...xs].sort((p, q) => p - q);
    return s[Math.floor(s.length / 2)] ?? 0;
  };
  return mid(appRows.map((r) => r.ry)) - mid(refRows.map((r) => r.ry));
}

/** Beyond this, "the nearest element" stops meaning anything and an unpaired report is truer. */
const MAX_COST = 90;

/**
 * The ceiling for the order-preserving pass, and it is deliberately higher than `MAX_COST`.
 *
 * A pair that survives an order constraint has proved more than a nearest-neighbour pair: it is
 * consistent with every other pair in the same list. So distance alone is weaker evidence against
 * it, and a row that drifted 40px because three rows above it are taller is still that row.
 */
const ALIGN_MAX = 170;

/** The same cost, with the row gate lifted — order does the work the gate was doing. */
function alignCost(a, b) {
  const c = cost(a, b);
  if (c !== Infinity) return c;
  const dy = Math.abs(a.ry - b.ry);
  const sizeGateFailed = (() => {
    const fa = num(a.fs);
    const fb = num(b.fs);
    if (!fa || !fb) return false;
    return Math.max(fa, fb) / Math.min(fa, fb) > 1.35;
  })();
  // The TYPE-SIZE gate stays absolute: a figure and a sentence are not the same thing at any
  // distance, in any order. Only the row gate is what order replaces.
  if (sizeGateFailed) return Infinity;
  /**
   * AND A BOX-SIZE GATE, which the first version of this pass did not have and needed.
   *
   * Measured straight after writing it: 407 pairs came out with wildly mismatched boxes — a
   * `doos 9x9` against a `vlak 170x28`, an 8px bar against a 41px row. Order alone does not stop
   * that, because a sequence with one extra small element will happily align it with whatever
   * sits at that position. `cost` gated it on FONT size, which two boxes without text do not
   * have.
   *
   * Two and a half times in either dimension. That is loose enough for a row that carries one
   * more line than its counterpart and tight enough that a marker cannot pair with a band.
   */
  const wRatio = Math.max(a.w, b.w) / Math.max(Math.min(a.w, b.w), 1);
  const hRatio = Math.max(a.h, b.h) / Math.max(Math.min(a.h, b.h), 1);
  if (wRatio > 2.5 || hRatio > 2.5) return Infinity;
  const dx = Math.abs(a.rx - b.rx);
  const dw = Math.abs(a.w - b.w);
  const dh = Math.abs(a.h - b.h);
  /* The same tie-break as the greedy pass. Without it the two passes disagreed about the same
     pair — cross-kind was worth 40 in one and impossible in the other, so an element the greedy
     pass had matched could not survive the order-preserving one. `sameBox` is recomputed here
     because this pass has its own geometry. */
  const wMax = Math.max(a.w, b.w, 1);
  const hMax = Math.max(a.h, b.h, 1);
  const sameBox = dx <= 4 && dy <= 24 && dw / wMax <= 0.06 && dh / hMax <= 0.25;
  const kind = kindOf(a) === kindOf(b) ? 0 : sameBox ? 40 : 400;
  return dy * 1.1 + dx + (dw + dh) * 0.35 + kind;
}

/**
 * @param refRows rows inside the reference card, @param appRows rows inside the app card,
 * both already filtered to the card and carrying `rx`/`ry` relative to its box.
 * @returns {{pairs: [object, object][], refOnly: object[], appOnly: object[]}}
 */
export function pairElements(refRows, appRows) {
  const candidates = [];
  for (const a of refRows) {
    for (const b of appRows) {
      const c = cost(a, b);
      if (c <= MAX_COST) candidates.push({ c, a, b });
    }
  }
  candidates.sort((p, q) => p.c - q.c || p.a.i - q.a.i || p.b.i - q.b.i);

  const usedRef = new Set();
  const usedApp = new Set();
  const pairs = [];
  for (const { a, b } of candidates) {
    if (usedRef.has(a.i) || usedApp.has(b.i)) continue;
    usedRef.add(a.i);
    usedApp.add(b.i);
    pairs.push([a, b]);
  }
  /**
   * SECOND PASS: the same words, wherever they are.
   *
   * The row gate is deliberately tight, and it leaves behind pairs that are obviously the same
   * thing — "doelen samen" on both sides, nineteen pixels apart, reported as two findings ("only
   * hers" and "only ours") for one element that simply sits lower. Measured, that double-counting
   * was a large share of everything in the loudest band.
   *
   * Identical text is the one signal strong enough to pair across any distance without inventing
   * anything: two elements reading "Vastgelegd voor rekeningen" are the same element, and the
   * distance between them is the finding rather than their existence. Numbers are excluded — the
   * two documents hold different data, so equal figures would be coincidence, and unequal ones
   * would never match anyway.
   */
  const words = (r) => (r.text ?? "").toLowerCase().replace(/[^a-z]/g, "");
  const leftRef = refRows.filter((r) => !usedRef.has(r.i));
  const leftApp = appRows.filter((r) => !usedApp.has(r.i));
  for (const a of leftRef) {
    if (words(a).length < 4) continue;
    const b = leftApp.find((x) => !usedApp.has(x.i) && words(x) === words(a));
    if (!b) continue;
    /* Identical words are strong evidence and not proof. A label that appears twice — once as a
       27x27 tile's accessible name and once as a 234px row heading — matched across the card and
       produced a pair whose two boxes share nothing. Measured: 61 such pairs, every one of them
       from this pass rather than from the cost function, which gates size and kind. Three times
       in either dimension is looser than the cost function allows and still refuses that. */
    const wr = Math.max(a.w, b.w) / Math.max(Math.min(a.w, b.w), 1);
    const hr = Math.max(a.h, b.h) / Math.max(Math.min(a.h, b.h), 1);
    if (wr > 3 || hr > 3) continue;
    usedRef.add(a.i);
    usedApp.add(b.i);
    pairs.push([a, b]);
  }

  /**
   * THIRD PASS: order-preserving alignment on what is left.
   *
   * Greedy "cheapest pair first" is right for unambiguous pairs and wrong for a LIST. When two
   * lists carry the same rows with a cumulative drift, the middle pairs cheaply and claims the
   * partners the ends needed, so her first row and our last are each reported alone — one block
   * counted twice as "only hers" and "only ours". Measured on "Trends per categorie": two
   * `lijn 354x27` two pixels apart, both unpaired, both in the loudest band.
   *
   * Reading order is the one thing a list guarantees: whatever pairs with what, the order cannot
   * cross. So the leftovers are sorted top-to-bottom and aligned with a Needleman-Wunsch pass —
   * a pair, a skip on her side, or a skip on ours, whichever is cheapest over the WHOLE sequence
   * rather than one pair at a time. Crossing pairs are impossible by construction, which is
   * exactly the property greedy lacks.
   *
   * The gate is looser here (`ALIGN_MAX`) than in the greedy pass on purpose: a pair that
   * survives an order constraint has already proved far more than a nearest-neighbour pair, so
   * distance alone is weaker evidence against it. Elements of a different KIND still cannot pair
   * unless their boxes agree — `cost` keeps that gate.
   */
  const byReading = (xs) => [...xs].sort((p, q) => p.ry - q.ry || p.rx - q.rx);
  const restRef = byReading(refRows.filter((r) => !usedRef.has(r.i)));
  const restApp = byReading(appRows.filter((r) => !usedApp.has(r.i)));

  if (restRef.length && restApp.length && restRef.length * restApp.length <= 40000) {
    const SKIP = ALIGN_MAX;
    const n = restRef.length;
    const m = restApp.length;
    // dp[i][j] = cheapest alignment of the first i of hers against the first j of ours.
    const dp = Array.from({ length: n + 1 }, () => new Float64Array(m + 1));
    for (let i = 1; i <= n; i++) dp[i][0] = i * SKIP;
    for (let j = 1; j <= m; j++) dp[0][j] = j * SKIP;
    for (let i = 1; i <= n; i++) {
      for (let j = 1; j <= m; j++) {
        const c = alignCost(restRef[i - 1], restApp[j - 1]);
        dp[i][j] = Math.min(
          dp[i - 1][j - 1] + (c === Infinity ? 1e9 : c),
          dp[i - 1][j] + SKIP,
          dp[i][j - 1] + SKIP,
        );
      }
    }
    // Walk back and take only the diagonal steps that actually beat two skips.
    let i = n;
    let j = m;
    while (i > 0 && j > 0) {
      const c = alignCost(restRef[i - 1], restApp[j - 1]);
      const diag = dp[i - 1][j - 1] + (c === Infinity ? 1e9 : c);
      if (diag <= dp[i - 1][j] + SKIP && diag <= dp[i][j - 1] + SKIP && c < ALIGN_MAX) {
        usedRef.add(restRef[i - 1].i);
        usedApp.add(restApp[j - 1].i);
        pairs.push([restRef[i - 1], restApp[j - 1]]);
        i -= 1;
        j -= 1;
      } else if (dp[i - 1][j] + SKIP <= dp[i][j - 1] + SKIP) {
        i -= 1;
      } else {
        j -= 1;
      }
    }
  }

  return {
    pairs,
    refOnly: refRows.filter((r) => !usedRef.has(r.i)),
    appOnly: appRows.filter((r) => !usedApp.has(r.i)),
  };
}

/**
 * Every property worth comparing on a paired element, and why each one is here.
 *
 * This is the whole reason the file exists: the old list held fifteen and skipped the typeface,
 * the text ink of three borders, background images and every pseudo-element.
 */
export const ELEMENT_KEYS = [
  // Type — what the words look like.
  "fs",
  "fw",
  "ff",
  "lh",
  "ls",
  "tt",
  "color",
  // Ground and edge.
  "bg",
  "bgImage",
  "borderTop",
  "borderBottom",
  "borderLeft",
  "borderRight",
  "shadow",
  "opacity",
  // Shape and rhythm.
  "radius",
  "pad",
  "gapStyle",
  // Box. Compared last because a width difference is usually a consequence of one above it.
  "w",
  "h",
];

/** The pseudo-element fields, compared on both `::before` and `::after`. */
export const PSEUDO_KEYS = [
  "content",
  "w",
  "h",
  "bg",
  "position",
  "inset",
  "radius",
  "border",
  "opacity",
  "transform",
];
