/* ONE FRAME: where every disc, wire and thread is. A scene fills one, and two of them are mixed
   while the reader scrolls from one part of the page to the next. */

export type Rgb = readonly [number, number, number];
export const WINE: Rgb = [90, 20, 36];
export const BRASS: Rgb = [201, 168, 108];
export const WHITE: Rgb = [246, 244, 240];
export const GREY: Rgb = [185, 182, 177];
export const INK: Rgb = [35, 21, 24];

/** The points of a wire. */
const POINTS = 160;
/** Which wire is what: the arm, a thread for each of the discs, and what else carries something. */
const THREAD = 6;
export const LINK = 17;

/** `free`: how far it turns by itself. `turn`: a turn the scene asks for. `open`: only its outline. */
export interface Disc { x: number; y: number; r: number; c: Rgb; free: number; lean: number; turn?: number; open?: number; dial?: Dial }
/** A face with the days of the month round its edge, and a bead on one of them. */
export interface Dial { day: number; days: number; o: number }
/** `part`: how much of it is drawn, from its start. */
export interface Wire { p: Float32Array; w: number; o: number; part?: number }
export interface Ring { x: number; y: number; r: number; w: number; sweep: number }
export interface Figure { x: number; y: number; size: number; o?: number }
type Place = 'on' | 'under' | 'right' | 'start';
export interface Label { place: Place; gap: number; o: number }
export type P = readonly [number, number];

export class Frame {
  discs: Disc[] = [];
  wires: Wire[] = [];
  labels: Label[] = [];
  ring?: Ring;
  figure?: Figure;
  /** Its wires are drawn where they are, and do not come down from above. */
  rests = false;
  /** The day the reader has scrolled to, and where its words stand. */
  cursor?: { x: number; y: number; day: number };

  curve(slot: number, at: (t: number) => P, w: number, o = 1) {
    const p = new Float32Array(POINTS * 2);
    for (let i = 0; i < POINTS; i++) [p[i * 2], p[i * 2 + 1]] = at(i / (POINTS - 1));
    this.wires[slot] = { p, w, o };
  }

  line(slot: number, a: P, b: P, w = 1.3, o = 1) {
    this.curve(slot, (t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t], w, o);
  }

  /** A disc on its own thread, swung `angle` out of the vertical. */
  hang(i: number, from: P, length: number, r: number, c: Rgb, angle: number, free = 0): Disc {
    const [s, k] = [Math.sin(angle), Math.cos(angle)];
    this.line(THREAD + i, from, [from[0] + s * length, from[1] + k * length]);
    return (this.discs[i] = { x: from[0] + s * (length + r), y: from[1] + k * (length + r), r, c, free, lean: angle });
  }
}

const smooth = (t: number) => t * t * t * (t * (t * 6 - 15) + 10);
const clamp = (n: number) => Math.min(1, Math.max(0, n));
const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

/** What is in both frames moves over. What is in one of them is hoisted out of sight or let down;
    what hangs on nothing shrinks away, or grows. A disc of another colour turns over to it. */
export function mix(a: Frame, b: Frame, k: number, height: number): Frame {
  if (k <= 0) return a;
  if (k >= 1) return b;
  const f = new Frame();
  const e = smooth(k);
  const up = height * 1.05;
  const goes = -up * smooth(clamp(k * 1.12));
  const comes = -up * (1 - smooth(clamp(k * 1.12 - 0.12)));
  const less = 1 - smooth(clamp(k * 2.4));
  const more = smooth(clamp(k * 2.4 - 1.4));
  for (let i = 0; i < 11; i++) {
    const [p, q] = [a.discs[i], b.discs[i]];
    if (p && q) {
      const other = p.c.some((n, j) => Math.abs(n - q.c[j]) > 12);
      const flat = Math.round((p.turn ?? 0) / Math.PI) * Math.PI;
      f.discs[i] = {
        x: lerp(p.x, q.x, e), y: lerp(p.y, q.y, e), r: lerp(p.r, q.r, e), c: e < 0.5 ? p.c : q.c,
        free: lerp(p.free, q.free, e), lean: lerp(p.lean, q.lean, e), turn: flat + (other ? e * Math.PI : 0), open: lerp(p.open ?? 0, q.open ?? 0, e),
      };
      const dial = p.dial ? { ...p.dial, o: p.dial.o * less } : q.dial && { ...q.dial, o: q.dial.o * more };
      if (dial) f.discs[i].dial = dial;
    } else if (p) f.discs[i] = a.wires[THREAD + i] ? { ...p, y: p.y + goes } : { ...p, r: p.r * less };
    else if (q) f.discs[i] = b.wires[THREAD + i] ? { ...q, y: q.y + comes } : { ...q, r: q.r * more };
  }
  // While a disc is on its way it hangs from the ceiling, not from an arm it has left behind.
  const aloft = smooth(clamp(Math.min(k, 1 - k) * 3.2));
  const aloftWire = (p: Float32Array) => {
    const rise = (Math.min(p[1], -height * 0.3) - p[1]) * aloft;
    return p.map((v, j) => (j % 2 === 0 ? v : v + rise * (1 - (j - 1) / (p.length - 2))));
  };
  const drawn = (w: Wire, part: number): Wire => ({ ...w, part });
  const shift = (w: Wire, dy: number): Wire => ({ ...w, p: w.p.map((v, j) => (j % 2 === 0 ? v : v + dy)) });
  // The line of the month is picked up and becomes the arm that the figure hangs from.
  const picked = a.rests && b.figure ? a.wires[5] : undefined;
  const written = smooth(clamp(k * 1.9 - 0.75));
  // Its threads follow it: from the ceiling to its middle, and from its ends to the figure.
  const picks = (i: number, q: Wire): Wire => {
    const arm = f.wires[0].p;
    const n = q.p.length;
    const near = (x: number) => { let j = 0; for (let m = 2; m < n; m += 2) if (Math.abs(arm[m] - x) < Math.abs(arm[j] - x)) j = m; return arm[j + 1]; };
    const [from, to] = i === LINK ? [q.p[1], near(q.p[0])] : [near(q.p[0]), q.p[n - 1]];
    const s = smooth(clamp(k * 2 - 1));
    return { ...q, p: q.p.map((v, j) => (j % 2 === 0 ? v : lerp(from, to, (j - 1) / (n - 2)))), part: s };
  };
  for (let i = 0; i < 24; i++) {
    const [p, q] = [a.wires[i], b.wires[i]];
    if (picked && i === 5) continue;
    if (picked && !p && q) {
      f.wires[i] = i === 0 ? { p: picked.p.map((v, j) => lerp(v, q.p[j], e)), w: lerp(picked.w, q.w, e), o: 1 } : picks(i, q);
      continue;
    }
    if (p && q) {
      const both = p.p.map((v, j) => lerp(v, q.p[j], e));
      f.wires[i] = { p: i >= THREAD && i < LINK ? aloftWire(both) : both, w: lerp(p.w, q.w, e), o: lerp(p.o, q.o, e) };
    } else if (p) f.wires[i] = a.rests ? drawn(p, less) : shift(p, goes);
    else if (q) f.wires[i] = b.rests ? drawn(q, smooth(clamp(k * 1.5 - 0.5))) : shift(q, comes);
  }
  if (a.ring) f.ring = { ...a.ring, sweep: 1 - smooth(clamp(k * 1.7)) };
  if (b.ring) f.ring = { ...b.ring, sweep: smooth(clamp(k * 1.7 - 0.7)) };
  if (a.figure) f.figure = { ...a.figure, y: a.figure.y + goes };
  if (b.figure) f.figure = picked ? { ...b.figure, size: b.figure.size * lerp(0.82, 1, written), o: written } : { ...b.figure, y: b.figure.y + comes };
  return f;
}
