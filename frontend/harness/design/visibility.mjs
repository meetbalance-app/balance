/**
 * Sorting findings by what a reader NOTICES, not by file or by property name.
 *
 * A broad probe produces hundreds of differences, and a list in DOM order buries a wrong headline
 * colour under forty half-pixel paddings. The owner has to be able to draw a line partway down
 * and know that everything above it matters more than everything below — so the order has to be
 * about the eye, not about the code.
 *
 * Three things decide it, and they multiply because they compound: an invisible property on a
 * huge element is still invisible, and a loud property on a 2px element is still 2px.
 *
 *  1. WHICH property. A missing element or a wrong colour is seen instantly; a letter-spacing of
 *     0.01em is not seen at all.
 *  2. HOW FAR out it is. 40px against 41px and 40px against 13px are the same property and not
 *     the same problem.
 *  3. HOW BIG the thing is, and how high on the page. Area under a square root, because a card
 *     four times the size of another is not four times as noticeable.
 */

/** Seen instantly → never seen. Absence is at the top because it is not a difference of degree. */
const WEIGHT = {
  exists: 12,
  color: 10,
  bg: 9.5,
  fs: 10,
  ff: 9,
  bgImage: 8,
  opacity: 8,
  drawing: 8,
  fw: 7,
  tt: 7,
  content: 7,
  borderTop: 6,
  borderBottom: 6,
  borderLeft: 6,
  borderRight: 6,
  border: 6,
  h: 5.5,
  w: 5,
  "gap-above": 5,
  shadow: 4.5,
  radius: 4,
  pad: 4,
  gapStyle: 4,
  inset: 4,
  position: 4,
  lh: 3,
  ls: 2.5,
  count: 6,
  viewBox: 2,
  strokeWidth: 4,
  strokeLinecap: 2,
  transform: 5,
};

const num = (v) => {
  const m = String(v ?? "").match(/-?\d+(\.\d+)?/);
  return m ? parseFloat(m[0]) : null;
};

const rgb = (v) => {
  const m = String(v ?? "").match(/rgba?\(([^)]+)\)/);
  if (!m) return null;
  const n = m[1].split(",").map((x) => parseFloat(x));
  return n.length >= 3 ? n.slice(0, 3) : null;
};

/**
 * 0…1 — how far apart the two values are, on the property's own terms.
 *
 * Colour uses plain RGB distance rather than a perceptual metric: this is a sort key, not a
 * contrast gate, and the palette work has its own ΔE tooling for the cases where that matters.
 */
function magnitude(key, ref, app) {
  if (ref == null || app == null) return 1;
  const a = rgb(ref);
  const b = rgb(app);
  if (a && b) {
    const d = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
    return Math.min(1, d / 120);
  }
  const x = num(ref);
  const y = num(app);
  if (x !== null && y !== null) {
    const scale = Math.max(Math.abs(x), Math.abs(y), 1);
    // Half a pixel on a 40px figure is nothing; half a pixel on a 1px rule is the whole rule.
    return Math.min(1, Math.abs(x - y) / scale / 0.35);
  }
  return String(ref).trim() === String(app).trim() ? 0 : 1;
}

/**
 * Does this element put ANY ink on the screen?
 *
 * The first broad run put "a 525x92 box exists on one side and not the other" at the top of the
 * list, and that box is a layout wrapper: no ground, no edge, no text, no icon. Its presence is
 * invisible by definition — what a reader sees is whether the things INSIDE it moved, and those
 * are separate findings with their own scores. Two documents that share no markup will always
 * disagree about wrappers, so scoring them loudly buries everything that can actually be seen.
 */
export function paints(row, groundBg = null) {
  /* A ground the same colour as the ground under it is not a ground. Our transactions toolbar is
     a `bg-bg-surface` block on a `bg-bg-surface` card — the same twelve digits — and it took the
     two loudest places in the whole report for a rectangle nobody can see. The card's own
     background is passed in so this stays distinguishable from a genuinely tinted block. */
  const ownGround = row?.bg && row.bg !== groundBg;
  return Boolean(
    row?.text ||
    row?.icon ||
    ownGround ||
    row?.bgImage ||
    row?.shadow ||
    row?.borderTop ||
    row?.borderBottom ||
    row?.borderLeft ||
    row?.borderRight ||
    row?.before ||
    row?.after,
  );
}

/**
 * @param finding {{key: string, ref: any, app: any}}
 * @param box {{w: number, h: number, y: number}} the element's box (app side where it exists)
 * @param pageHeight total document height, so "high on the page" means the same at any length
 * @param inked whether the element paints anything at all (see `paints`)
 */
export function visibilityScore(finding, box, pageHeight, inked = true) {
  const weight = (WEIGHT[finding.key] ?? 3) * (inked ? 1 : 0.02);
  const mag = magnitude(finding.key, finding.ref, finding.app);
  const area = Math.max(1, (box?.w ?? 0) * (box?.h ?? 0));
  // A 6px chip and a 600px card differ by a factor of 10 here, not 10 000.
  const size = Math.sqrt(area) / 10;
  // Everything above the fold is worth more than everything below it, but never worth nothing.
  const height = Math.max(1, pageHeight || 1);
  const position = 1.35 - 0.35 * Math.min(1, (box?.y ?? 0) / height);
  return weight * mag * Math.min(size, 12) * position;
}

/** Four bands, so the list can be read without reading the numbers, and a line can be drawn. */
export function visibilityBand(score) {
  if (score >= 40) return "SPRINGT ERUIT";
  if (score >= 12) return "merkbaar";
  if (score >= 1) return "subtiel";
  return "structuur — niets te zien, alleen andere DOM";
}
