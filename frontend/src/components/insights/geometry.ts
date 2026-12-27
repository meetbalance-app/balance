/**
 * The Insights charts' geometry: plain numbers in, positions out.
 *
 * Every chart on the page is hand-drawn SVG in the designer's own viewBox, so the rules that decide
 * where a line, a band or a label goes live here and are tested without a DOM. Nothing here takes
 * a money field and nothing rounds: the components hand over numbers, and rounding is the
 * formatter's job (ADR-0003).
 *
 * THREE READINGS THE MONTH RESPONSE DOES NOT CARRY are derived here from the series it does carry:
 * a grid cell's own normal, what each ribbon month kept, and the net-worth change over twelve
 * months. They live here rather than in a component so they are tested, held to the backend's
 * tolerance and kept in one place, and so they can leave in one piece the day the server sends
 * them.
 */

/** The backend's MONEY_EPSILON (ADR-0003): two amounts closer than this are the same amount. */
const MONEY_EPSILON = 0.005;

/** `value` from the domain [d0, d1] onto the range [r0, r1]. Every domain built below is open. */
export function linearScale(
  d0: number,
  d1: number,
  r0: number,
  r1: number,
): (value: number) => number {
  return (value) => r0 + ((value - d0) / (d1 - d0)) * (r1 - r0);
}

/** A flat series still needs room to be drawn in; equal ends would divide by zero. */
function opened(lo: number, hi: number): [number, number] {
  if (hi - lo > 1e-9) return [lo, hi];
  const pad = Math.max(1, Math.abs(hi) * 0.1);
  return [lo - pad, hi + pad];
}

/**
 * The years chart's vertical domain, as she draws it: 15% of the range below the lowest month,
 * never under zero, and 12% above the highest.
 */
export function yearsDomain(values: readonly number[]): [number, number] {
  if (values.length === 0) return [0, 1];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const [lo, hi] = opened(Math.max(0, min - 0.15 * (max - min)), max + 0.12 * (max - min));
  return [Math.max(0, lo), hi];
}

/**
 * The ribbon's and net worth's domain, as she draws them: a share of the lowest value below it and
 * of the highest above it. Taken of the value's SIZE, so a negative net worth still lands inside
 * the plot; her `min × .96` would put a negative minimum above itself.
 */
export function proportionalDomain(
  values: readonly number[],
  below: number,
  above: number,
): [number, number] {
  if (values.length === 0) return [0, 1];
  const min = Math.min(...values);
  const max = Math.max(...values);
  return opened(min - below * Math.abs(min), max + above * Math.abs(max));
}

/** Her axis step (brief §6): the first of 1, 2, 2.5 or 5 × 10ⁿ covering a quarter of the range.
 *  @internal Test seam (#1560): the test pins her steps without drawing an axis. */
export function niceStep(range: number): number {
  if (!Number.isFinite(range) || range <= 0) return 1;
  const raw = range / 4;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  // A hair of slack, so 400 / 4 still reads as a step of exactly 100 after the division.
  const step = [1, 2, 2.5, 5].map((k) => k * magnitude).find((s) => s >= raw * (1 - 1e-9));
  return step ?? 10 * magnitude;
}

/** The ticks on that step: every multiple of it from `lo` up to `hi`. */
export function axisTicks(lo: number, hi: number): number[] {
  const step = niceStep(hi - lo);
  const ticks: number[] = [];
  // Counted in whole steps rather than accumulated, which drifts off the round value. `k === 0`
  // also catches −0, which the formatter would print with a minus.
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) {
    ticks.push(k === 0 ? 0 : k * step);
  }
  return ticks;
}

/**
 * The band of §3 as a rect: at least `minHeight` high and inside the plot. A thinner band grows
 * about its own centre, then the whole rect is held inside [top, bottom]. `y` runs downwards, so
 * `hi` is the upper edge.
 */
export function bandRect(
  lo: number,
  hi: number,
  y: (value: number) => number,
  minHeight: number,
  top: number,
  bottom: number,
): { y: number; height: number } {
  const clamp = (v: number) => Math.min(bottom, Math.max(top, v));
  const upper = clamp(y(hi));
  const lower = clamp(y(lo));
  const height = Math.min(bottom - top, Math.max(minHeight, lower - upper));
  const centred = upper - (height - (lower - upper)) / 2;
  return { y: Math.min(bottom - height, Math.max(top, centred)), height };
}

/**
 * A grid cell's ink against its own normal (brief §6): q = (v − N) / (0.4 · N), held to ±1. Above
 * normal the ink climbs to .65, below it fades to .03, and normal itself is .1. A month with no
 * normal yet draws at that .1, which claims nothing either way. A month a missing rate left
 * unmeasured has no ink at all — null, never the palest cell, which says "far below normal" (#1748).
 */
export function gridAlpha(value: number | null, normal: number | null): number | null {
  if (value === null) return null;
  if (normal === null) return 0.1;
  let q: number;
  if (normal > MONEY_EPSILON) q = Math.max(-1, Math.min(1, (value - normal) / (0.4 * normal)));
  else q = value > MONEY_EPSILON ? 1 : 0;
  return q >= 0 ? 0.1 + 0.55 * q : 0.1 + 0.07 * q;
}

/**
 * Which slot the pointer is over: its x in the viewBox, snapped to the nearest of `count` slots
 * that start at `x0` and stand `span` apart. Null while there is nothing to measure against.
 */
export function hoverIndex(
  offsetX: number,
  width: number,
  viewWidth: number,
  x0: number,
  span: number,
  count: number,
): number | null {
  if (width <= 0 || span <= 0 || count <= 0) return null;
  const slot = Math.round(((offsetX / width) * viewWidth - x0) / span);
  return Math.max(0, Math.min(count - 1, slot));
}

/** A viewBox position as a CSS percentage of its side: how the HTML labels follow the SVG. */
export function toPercent(value: number, of: number): string {
  return `${(value / of) * 100}%`;
}

/**
 * End labels pushed apart until no two are closer than `gap` (brief §6): top to bottom, each at
 * least `gap` below the one above; one that runs past `max` is pulled back and the push cascades
 * upward. Returned in the order given.
 */
export function spreadLabels(
  ys: readonly number[],
  gap: number,
  min: number,
  max: number,
): number[] {
  const order = ys.map((_, i) => i).sort((a, b) => ys[a]! - ys[b]!);
  const placed = order.map((i) => ys[i]!);
  for (let k = 0; k < placed.length; k++) {
    placed[k] = Math.max(placed[k]!, k === 0 ? min : placed[k - 1]! + gap);
  }
  const last = placed.length - 1;
  if (last >= 0 && placed[last]! > max) {
    placed[last] = max;
    for (let k = last - 1; k >= 0; k--) placed[k] = Math.min(placed[k]!, placed[k + 1]! - gap);
  }
  const out = ys.slice();
  order.forEach((i, k) => {
    out[i] = placed[k]!;
  });
  return out;
}

/**
 * The slope's labels (brief §7): labels that would collide form a group centred on the mean of
 * their lines, `gap` per line, and a group that grows into the next takes that one in too. Held
 * inside [top, bottom]. Returned in the order given.
 */
export function clusterLabels(
  ys: readonly number[],
  gap: number,
  top: number,
  bottom: number,
): number[] {
  const order = ys.map((_, i) => i).sort((a, b) => ys[a]! - ys[b]!);
  const groups = order.map((i) => ({ members: [i], sum: ys[i]! }));
  const start = (group: { members: number[]; sum: number }) => {
    const n = group.members.length;
    return Math.max(top, Math.min(bottom - (n - 1) * gap, group.sum / n - ((n - 1) * gap) / 2));
  };
  for (let k = 0; k + 1 < groups.length;) {
    const a = groups[k]!;
    const b = groups[k + 1]!;
    if (start(a) + a.members.length * gap > start(b) + 0.01) {
      a.members.push(...b.members);
      a.sum += b.sum;
      groups.splice(k + 1, 1);
      // A group that grew can now reach the one above it, so the scan starts over.
      k = 0;
    } else {
      k++;
    }
  }
  const out = ys.slice();
  for (const group of groups) {
    const at = start(group);
    group.members.forEach((i, k) => {
      out[i] = at + k * gap;
    });
  }
  return out;
}

/**
 * The ribbon's fill (brief §8), split where the lines cross: per step one quad while the gap keeps
 * its sign, two triangles meeting at the linearly interpolated crossing when it does not. Points
 * are [index, value], so the caller scales both axes. `surplus` means a ≥ b within the money
 * tolerance: a month that breaks even did not fall short. A step with a withheld end (null) has no
 * area: the gap is not known there, and a withheld month is not € 0 that fell short (#1581).
 */
export function splitAtCrossings(
  a: readonly (number | null)[],
  b: readonly (number | null)[],
): { surplus: boolean; points: [number, number][] }[] {
  const pieces: { surplus: boolean; points: [number, number][] }[] = [];
  for (let i = 0; i + 1 < Math.min(a.length, b.length); i++) {
    const a0 = a[i];
    const a1 = a[i + 1];
    const b0 = b[i];
    const b1 = b[i + 1];
    if (a0 == null || a1 == null || b0 == null || b1 == null) continue;
    const d0 = a0 - b0;
    const d1 = a1 - b1;
    const up0 = d0 > -MONEY_EPSILON;
    const up1 = d1 > -MONEY_EPSILON;
    if (up0 === up1) {
      pieces.push({
        surplus: up0,
        points: [
          [i, a0],
          [i + 1, a1],
          [i + 1, b1],
          [i, b0],
        ],
      });
      continue;
    }
    const f = Math.min(1, Math.max(0, d0 / (d0 - d1)));
    const cross: [number, number] = [i + f, a0 + f * (a1 - a0)];
    pieces.push({ surplus: up0, points: [[i, a0], cross, [i, b0]] });
    pieces.push({ surplus: up1, points: [cross, [i + 1, a1], [i + 1, b1]] });
  }
  return pieces;
}

/** "2026-09" as a count of months, so the distance between two months is a number of months. */
export function monthOrdinal(month: string): number {
  return Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1;
}

/** Consecutive stretches of `ordinals`, as lists of indices: a line breaks where a month is missing. */
export function runs(ordinals: readonly number[]): number[][] {
  const out: number[][] = [];
  ordinals.forEach((ordinal, i) => {
    const current = out[out.length - 1];
    const previous = current === undefined ? undefined : ordinals[current[current.length - 1]!];
    if (current !== undefined && previous === ordinal - 1) current.push(i);
    else out.push([i]);
  });
  return out;
}

/**
 * How a label at `fraction` of the plot's width is anchored: flush left near the left edge, flush
 * right near the right one (brief §9), centred in between — her drawing's thresholds.
 */
export function edgeAlign(fraction: number): "start" | "middle" | "end" {
  if (fraction > 0.8) return "end";
  return fraction < 0.125 ? "start" : "middle";
}

function lastAtOrBefore<T extends { month: string }>(
  points: readonly T[],
  ordinal: number,
): T | undefined {
  let found: T | undefined;
  for (const point of points) if (monthOrdinal(point.month) <= ordinal) found = point;
  return found;
}

/** The point for `month`, or for the last month before it that has one. */
export function pointAt<T extends { month: string }>(
  points: readonly T[],
  month: string,
): T | undefined {
  return lastAtOrBefore(points, monthOrdinal(month));
}

/**
 * Who grew and who shrank the most in share of spending (brief §7), over every category and not
 * only the lines drawn. Null for a side nobody moved to.
 */
export function slopeMovers<T extends { previous: number; current: number }>(
  shares: readonly T[],
): { grower: T | null; shrinker: T | null } {
  let grower: T | null = null;
  let shrinker: T | null = null;
  for (const share of shares) {
    const moved = share.current - share.previous;
    if (moved > 1e-9 && (grower === null || moved > grower.current - grower.previous)) {
      grower = share;
    }
    if (moved < -1e-9 && (shrinker === null || moved < shrinker.current - shrinker.previous)) {
      shrinker = share;
    }
  }
  return { grower, shrinker };
}

/**
 * The slope's vertical scale (brief §7): the square root of the share, so a small category is not
 * pressed flat against the axis. Zero sits at `bottom` and the largest share drawn, with her 5% of
 * headroom, at `top`.
 */
export function slopeScale(
  shares: readonly number[],
  top: number,
  bottom: number,
): (share: number) => number {
  const max = Math.max(0, ...shares) * 1.05;
  return (share) => bottom - Math.sqrt(Math.max(0, share) / (max > 0 ? max : 1)) * (bottom - top);
}

/**
 * Her §3.2 (#1666): the thin line pointed at. At the month under the pointer the line nearest the
 * pointer's height, marked or thin, is the candidate; it is pointed at only when it is a thin one
 * within `within` viewBox units. A marked line nearer than every thin one keeps the pointer.
 */
export function pointedThinYear(
  candidates: readonly { year: number; y: number; thin: boolean }[],
  pointerY: number,
  within = 14,
): number | null {
  let best: { year: number; distance: number; thin: boolean } | null = null;
  for (const c of candidates) {
    const distance = Math.abs(c.y - pointerY);
    if (best === null || distance < best.distance) best = { year: c.year, distance, thin: c.thin };
  }
  return best !== null && best.thin && best.distance < within ? best.year : null;
}
