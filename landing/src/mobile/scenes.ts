/* WHAT HANGS IN FRONT OF THE WALL, part by part: one or two discs, and the wires that carry them.
   Everything is drawn in the units of the design: 1440 by 900 when the window is wide, 390 by 844
   when it is tall (`--u` in page.css is the same unit). The same few discs go
   through the whole page: 0 is wine; 1 is brass at first, and turns over to another colour in most
   parts; 2 is the small one beside it. 3 to 7 are the smaller bills, and later what is bought. */

import type { UntangleCopy } from '../copy';
import { TODAY, monthOf } from '../page/example';
import { BRASS, Frame, GREY, LINK, WHITE, WINE, type P, type Rgb } from './frame';

/** What the month went to: each category with its sum and the day it is paid, the largest first. */
export interface Bill { cat: string; amount: number; day: number; text: string }
export function billsOf(u: UntangleCopy): Bill[] {
  const sums = new Map<string, Bill>();
  const add = (cat: string, amount: number, day: number, text: string) => {
    const b = sums.get(cat) ?? { cat, amount: 0, day, text };
    b.amount += amount;
    sums.set(cat, b);
  };
  for (const r of u.rows) if (r.amount < 0 && r.cat) add(r.cat, -r.amount, r.day, r.text);
  for (const b of u.upcoming) add(b.cat, b.amount, b.day, b.party);
  return [...sums.values()].sort((a, b) => b.amount - a.amount).slice(0, 6);
}
/** The disc of a bill: the largest is the wine one. */
export const discOf = (i: number) => (i ? i + 2 : 0);

export interface Household { bills: Bill[]; days: number; balance: number[] }
export const householdOf = (u: UntangleCopy, days: number): Household => ({ bills: billsOf(u), days, balance: monthOf(u, days).map((d) => d.balance) });

/** What the reader may buy: the size and the colour it hangs in. */
export const GOODS: { r: number; c: Rgb }[] = [{ r: 30, c: BRASS }, { r: 48, c: BRASS }, { r: 88, c: WHITE }, { r: 145, c: WINE }, { r: 160, c: WINE }];

export interface Env {
  /** Where the rail is, 58 of the design down, in a tall window. */
  rail: number;
  /** How far the picture of the app is still drawn up. */
  drop: number;
  W: number; H: number; wide: boolean; u: number; t: number;
  /** How far the reader is through the part, 0 to 1. */
  p: number;
  tilt: number[]; swing: number[]; beam: number;
  home: Household;
  /** How far each thing has come from its word up to the beam. */
  buys: number[];
  /** 0 while the number hangs alone in the middle, 1 once something hangs across from it. */
  aside: number;
  figureWidth: (size: number) => number;
  box: (what: string) => { x: number; y: number; w: number; h: number } | null;
}

const clamp = (n: number) => Math.min(1, Math.max(0, n));
const ease = (t: number) => { const c = clamp(t); return c * c * (3 - 2 * c); };
const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

/** The rail is 58 px high in every tall window, so only what is under it gives way (`--u` in page.css). */
const RAIL = 58;
export const tallUnit = (W: number, H: number) => Math.min(W / 390, (H - RAIL) / (844 - RAIL));
export const railOf = (H: number, u: number) => (H + RAIL) / 2 - ((844 - RAIL) / 2) * u;

const pen = (e: Env) => {
  const x = (n: number) => e.W / 2 + (n - (e.wide ? 720 : 195)) * e.u;
  const y = (n: number) => (e.wide ? e.H / 2 + (n - 450) * e.u : e.rail + (n - RAIL) * e.u);
  return { x, y, at: (a: number, b: number): P => [x(a), y(b)], top: -e.H * 0.3 };
};

/** A bent arm through three points of the design, on a thread at `root`; gives the place at any x of it. */
function arm(f: Frame, e: Env, a: P, b: P, c: P, root: number, tilt: number) {
  const { at, top } = pen(e);
  const where = (t: number): P => [(1 - t) ** 2 * a[0] + 2 * t * (1 - t) * b[0] + t * t * c[0], (1 - t) ** 2 * a[1] + 2 * t * (1 - t) * b[1] + t * t * c[1]];
  const find = (x: number) => { let [lo, hi] = [0, 1]; for (let i = 0; i < 24; i++) { const m = (lo + hi) / 2; if (where(m)[0] < x) lo = m; else hi = m; } return lo; };
  const pin = at(...where(find(root)));
  const [k, s] = [Math.cos(tilt), Math.sin(tilt)];
  const turned = (t: number): P => { const [x, y] = at(...where(t)); return [pin[0] + (x - pin[0]) * k - (y - pin[1]) * s, pin[1] + (x - pin[0]) * s + (y - pin[1]) * k]; };
  f.curve(0, turned, 1.7);
  f.line(LINK, [pin[0], top], pin);
  return (x: number) => turned(find(x));
}

/** A disc on a long thread of its own. */
function alone(f: Frame, e: Env, i: number, x: number, y: number, r: number, c: Rgb, free = 0) {
  const { at, top } = pen(e);
  const d = at(x, y);
  return f.hang(i, [d[0], top], d[1] - r * e.u - top, r * e.u, c, e.swing[i] * 0.22, free);
}

function hero(e: Env): Frame {
  const f = new Frame();
  const on = e.wide ? arm(f, e, [812, 232], [985, 160], [1270, 214], 985, e.tilt[0]) : arm(f, e, [96, 118], [176, 80], [334, 108], 172, e.tilt[0]);
  const v = e.wide ? { a: 812, b: 1270, big: [118, 150], small: [158, 38] } : { a: 96, b: 334, big: [50, 68], small: [66, 18] };
  f.hang(0, on(v.a), v.big[0] * e.u, v.big[1] * e.u, WINE, e.swing[0], 0.5);
  f.hang(1, on(v.b), v.small[0] * e.u, v.small[1] * e.u, BRASS, e.swing[1], 1);
  return f;
}

/** What the bank sends: a grey disc on a thread that goes the long way round. */
const LOOP: P[] = [[1010, -270], [1010, -180], [1010, -90], [1010, 0], [1010, 170], [800, 170], [800, 320], [800, 450], [960, 480], [1080, 430], [1220, 372], [1200, 200], [1090, 206], [1000, 211], [1010, 340], [1010, 520]];
function bank(e: Env): Frame {
  const f = new Frame();
  const { at } = pen(e);
  const s = e.wide ? 1 : 0.42;
  const spot = (x: number, y: number) => (e.wide ? at(x, y) : at(195 + (x - 1010) * s, 14 + y * s));
  const sway = (e.swing[0] * 60 + 7 * Math.sin(e.t * 0.5)) * s * e.u;
  f.curve(6, (t) => {
    const n = Math.min(4, Math.floor(t * 5));
    const [q, i] = [t * 5 - n, n * 3];
    const w = [(1 - q) ** 3, 3 * q * (1 - q) ** 2, 3 * q * q * (1 - q), q ** 3];
    const p = [0, 1].map((j) => w.reduce((sum, m, c) => sum + m * LOOP[i + c][j], 0));
    const [x, y] = spot(p[0], p[1]);
    return [x + sway * t * t, y];
  }, 1.5);
  const [x, y] = spot(1010, 520);
  const r = (e.wide ? 120 : 58) * e.u;
  f.discs[0] = { x: x + sway, y: y + r, r, c: GREY, free: 0, lean: e.swing[0] * 0.3 };
  return f;
}

function named(e: Env): Frame {
  const f = new Frame();
  if (e.wide) alone(f, e, 0, 1010, 520, 180, WINE); else alone(f, e, 0, 195, 224, 88, WINE);
  return f;
}

/** The month is one wire. A bill is an open ring until its day has come, and the brass bead is the day. */
function month(e: Env): Frame {
  const f = new Frame();
  f.rests = true;
  const { at, x: px, y: py } = pen(e);
  const { bills, days } = e.home;
  // It waits a moment on today.
  const q = clamp(e.p * 1.08);
  const day = q < 0.36 ? lerp(5, TODAY, ease(q / 0.36)) : q < 0.52 ? TODAY : lerp(TODAY, days, ease((q - 0.52) / 0.48));
  const sag = 26 + 5 * Math.sin(e.t * 0.6);
  const point = (d: number): P => {
    const t = (d - 1) / (days - 1);
    return e.wide ? at(112 + t * 1216, 548 + sag * (1 - (2 * t - 1) ** 2)) : at(62 + 5 * Math.sin(e.t * 0.6) * Math.sin(Math.PI * t), 92 + t * 312);
  };
  const [first, end] = e.wide ? [point(1)[1] - 14 * e.u, e.W] : [0, 0];
  if (e.wide) f.curve(5, (t) => { const x = t * end; const n = (x - px(112)) / (1216 * e.u); return [x, n >= 0 && n <= 1 ? point(1 + n * (days - 1))[1] : first + 14 * e.u + (n < 0 ? n : 1 - n) * 104 * e.u]; }, 1.5);
  else f.curve(5, (t) => { const y = lerp(-e.H * 0.3, py(420), t); const n = clamp((y - py(92)) / (312 * e.u)); return [point(1 + n * (days - 1))[0], y]; }, 1.4);
  let last = -9;
  let edge = -1e4;
  bills.map((b, i) => ({ b, i })).sort((a, c) => a.b.day - c.b.day).forEach(({ b, i }) => {
    const [x, y] = point(b.day);
    const r = Math.max(8, Math.min(26, 26 * (b.amount / bills[0].amount) ** 0.42)) * (e.wide ? 1 : 0.72) * e.u;
    const size = b.day > 1 && b.day < 4 ? Math.min(r, 10 * e.u) : r;
    // One that would lie against the bead before it is left out.
    const along = e.wide ? x : y;
    if (along - size < edge + 1) { f.labels[discOf(i)] = { place: 'under', gap: 0, o: 0 }; return; }
    edge = along + size;
    f.discs[discOf(i)] = { x, y, r: size, c: WINE, free: 0, lean: 0, open: 1 - ease(day - b.day + 1) };
    // Two bills a day apart share the room for one name.
    const room = b.day - last > 4;
    if (room) last = b.day;
    f.labels[discOf(i)] = { place: e.wide ? (b.day < 3 ? 'start' : 'under') : 'right', gap: (e.wide ? 40 : 36) * e.u - (e.wide ? 0 : r), o: room ? 1 : 0 };
  });
  const c = point(day);
  f.discs[1] = { x: c[0], y: c[1], r: (e.wide ? 13 : 9) * e.u, c: BRASS, free: 0, lean: 0 };
  f.cursor = e.wide ? { x: Math.min(c[0], px(1240)), y: c[1] - 80 * e.u, day: Math.round(day) } : { x: px(24), y: py(520), day: Math.round(day) };
  if (e.wide) f.line(LINK + 5, [c[0], c[1] - 66 * e.u], [c[0], c[1] - 13 * e.u], 1.3);
  return f;
}

/** What is left, across from what the reader buys. */
function number(e: Env): Frame {
  const f = new Frame();
  const { at, top } = pen(e);
  const a = e.aside;
  const v = e.wide ? { x: 720, y: 170, arm: [280, 420], size: [340, 260], from: -250, foot: 560, bow: 26, k: 1 } : { x: 195, y: 88, arm: [120, 142], size: [118, 76], from: -62, foot: 262, bow: 11, k: 0.37 };
  const root = at(v.x, v.y);
  f.line(LINK, [root[0], top], root);
  const reach = lerp(Math.min(v.arm[0], (e.figureWidth(v.size[0] * e.u) / e.u) * 0.34), v.arm[1], a);
  const beam = e.beam + e.tilt[0] * 0.5;
  const on = (x: number): P => {
    const y = v.bow * (x / reach) ** 2;
    return [root[0] + (x * Math.cos(beam) - y * Math.sin(beam)) * e.u, root[1] + (x * Math.sin(beam) + y * Math.cos(beam)) * e.u];
  };
  f.curve(0, (t) => on((t * 2 - 1) * reach), 1.7);
  // A long figure is written smaller, so that it keeps to its own side.
  const beside = Math.min(v.size[1], (v.size[1] * (e.wide ? 560 : 172) * e.u) / e.figureWidth(v.size[1] * e.u));
  const size = lerp(v.size[0], beside, a) * e.u;
  const middle = v.from * a;
  const half = Math.min(reach + v.from * a * 1, (e.figureWidth(size) / e.u) * 0.34);
  const foot = at(0, v.foot)[1] + (on(middle)[1] - root[1]) * 0.7;
  f.figure = { x: on(middle)[0], y: foot, size };
  [-1, 1].forEach((side, n) => {
    const p = on(middle + side * half);
    f.line(LINK + 1 + n, p, [p[0], foot - size * 0.725]);
  });
  e.buys.forEach((n, i) => {
    const word = n > 0.002 && e.box(`word${i}`);
    if (!word) return;
    const go = ease(n);
    const from = on(reach * 0.997);
    const r = GOODS[i].r * (e.wide ? 1 : 0.33) * e.u;
    const len = (e.wide ? 40 : 24) * e.u;
    const [s, k] = [Math.sin(e.swing[3 + i]), Math.cos(e.swing[3 + i])];
    const [wx, wy] = [word.x + word.w / 2, word.y];
    const x = lerp(wx, from[0] + s * (len + r), go);
    const y = lerp(wy, from[1] + k * (len + r), ease(n * 1.12));
    const size = r * ease(n * 1.4);
    f.discs[3 + i] = { x, y, r: size, c: GOODS[i].c, free: 0, lean: e.swing[3 + i] * go };
    f.line(9 + i, from, [x, y - size], 1.3, ease((n - 0.6) / 0.4));
    f.labels[3 + i] = { place: GOODS[i].r > 100 && e.wide ? 'on' : 'under', gap: (e.wide ? 20 : 9) * e.u, o: ease((n - 0.8) / 0.2) };
  });
  return f;
}

/** The app hangs on two threads; the frame is the page's own picture, the brass one its handle. */
function app(e: Env): Frame {
  const f = new Frame();
  const [box, line] = [e.box('app'), e.box('line')];
  if (!box || !line) return f;
  [0.24, 0.76].forEach((n, i) => f.line(LINK + 4 + i * 2, [box.x + box.w * n, -e.H * 0.3], [box.x + box.w * n, box.y - e.drop + 1]));
  const r = (e.wide ? 16 : 13) * e.u;
  const y = box.y + box.h + (e.wide ? 34 : 20) * e.u;
  f.discs[1] = { x: line.x, y: y + r, r, c: BRASS, free: 0, lean: 0 };
  f.line(LINK + 3, [line.x, box.y + box.h], [line.x, y]);
  return f;
}

/** Which of the six is told, and how far its disc has turned to the next. */
export const roomAt = (p: number, count = 6) => {
  const n = clamp(p) * (count - 0.001);
  const i = Math.floor(n);
  const turn = i < count - 1 ? ease((n - i - 0.7) / 0.3) : 0;
  return { index: turn > 0.5 ? i + 1 : i, turn: i + turn };
};
function rooms(e: Env): Frame {
  const f = new Frame();
  const d = e.wide ? alone(f, e, 1, 1060, 450, 180, BRASS) : alone(f, e, 1, 195, 168, 74, BRASS);
  d.turn = roomAt(e.p).turn * Math.PI;
  return f;
}

/** What the reader files once, and the same payment in the months after it: brass is the question. */
function learn(e: Env): Frame {
  const f = new Frame();
  const [y, r] = e.wide ? [400, 98] : [150, 50];
  (e.wide ? [800, 1040, 1280] : [75, 195, 315]).forEach((x, n) => alone(f, e, [1, 0, 2][n], x, y + (e.wide ? 40 : 20) * [0, 1, 0.4][n], r, n ? WINE : BRASS));
  for (const i of [0, 1, 2]) f.labels[i] = { place: 'on', gap: (e.wide ? 40 : 14) * e.u, o: 1 };
  return f;
}

function banks(e: Env): Frame {
  const f = new Frame();
  if (e.wide) alone(f, e, 1, 1030, 440, 200, WINE); else alone(f, e, 1, 195, 190, 92, WINE);
  f.labels[1] = { place: 'on', gap: (e.wide ? 52 : 18) * e.u, o: 1 };
  return f;
}

function rings(e: Env): Frame {
  const f = new Frame();
  const { at, top } = pen(e);
  const [x, y, r, d] = e.wide ? [1030, 450, 240, 68] : [195, 204, 118, 34];
  const c = at(x, y);
  f.ring = { x: c[0], y: c[1], r: r * e.u, w: 2, sweep: 1 };
  f.line(LINK, [c[0], top], [c[0], c[1] - r * e.u]);
  f.hang(1, [c[0], c[1] - r * e.u], (r - d) * e.u, d * e.u, BRASS, e.swing[1], 0);
  return f;
}

/** One line, and a disc that rolls along it as the reader does. */
function line(e: Env): Frame {
  const f = new Frame();
  f.rests = true;
  const { at } = pen(e);
  const v = e.wide ? { y: 470, a: 860, b: 1190, r: 66 } : { y: 226, a: 70, b: 300, r: 40 };
  const [x, y] = at(lerp(v.a, v.b, ease(e.p * 1.1)), v.y);
  f.line(5, [0, y], [e.W, y], 1.5);
  f.discs[1] = { x, y: y - v.r * e.u, r: v.r * e.u, c: WINE, free: 0, lean: 0 };
  return f;
}

/** What there will be to open: the month round the edge, and what is free to spend in the middle. */
function cloud(e: Env): Frame {
  const f = new Frame();
  const float = 7 * Math.sin(e.t * 0.5);
  const d = e.wide ? alone(f, e, 1, 1040, 462 + float, 262, WHITE) : alone(f, e, 1, 195, 216 + float * 0.5, 122, WHITE);
  d.dial = { day: 1 + (TODAY - 1) * ease(e.p * 1.7), days: e.home.days, o: 1 };
  return f;
}

/** We carry the heavy side. */
function lift(e: Env): Frame {
  const f = new Frame();
  const tilt = e.tilt[0] + 0.16 * (1 - ease(e.p * 2.6 + 0.2));
  const on = e.wide ? arm(f, e, [800, 262], [1010, 178], [1290, 120], 1010, tilt) : arm(f, e, [100, 124], [190, 84], [336, 60], 176, tilt);
  const v = e.wide ? { a: 800, b: 1290, big: [128, 160], small: [102, 44] } : { a: 100, b: 336, big: [46, 78], small: [40, 23] };
  f.hang(1, on(v.a), v.big[0] * e.u, v.big[1] * e.u, WHITE, e.swing[1], 0);
  f.hang(2, on(v.b), v.small[0] * e.u, v.small[1] * e.u, BRASS, e.swing[2], 0);
  return f;
}

function choice(e: Env): Frame {
  const f = new Frame();
  const on = e.wide ? arm(f, e, [420, 136], [720, 76], [1020, 136], 720, e.tilt[0] * 0.6) : arm(f, e, [104, 74], [195, 52], [286, 74], 195, e.tilt[0] * 0.6);
  const v = e.wide ? [420, 1020, 62, 170] : [104, 286, 28, 80];
  f.hang(0, on(v[0]), v[2] * e.u, v[3] * e.u, WINE, e.swing[0], 0);
  f.hang(1, on(v[1]), v[2] * e.u, v[3] * e.u, WHITE, e.swing[1], 0);
  [0, 1].forEach((i) => { f.labels[i] = { place: 'on', gap: (e.wide ? 44 : 20) * e.u, o: 1 }; });
  return f;
}

/** At the end two discs hang under each other, and they are the logo. */
function logo(e: Env): Frame {
  const f = new Frame();
  const [x, y, a, b, gap] = e.wide ? [720, 136, 44, 226, 16] : [195, 97, 25, 138, 10];
  const small = alone(f, e, 2, x, y, a, BRASS);
  f.hang(1, [small.x, small.y + a * e.u], gap * e.u, b * e.u, WHITE, e.swing[1] * 0.12, 0);
  return f;
}

/** The share card, 1200 by 630: large enough to be read at the size of a thumbnail. */
function card(e: Env): Frame {
  const f = new Frame();
  const on = arm(f, e, [1066, 150], [1230, 92], [1466, 124], 1180, 0);
  f.hang(0, on(1066), 62 * e.u, 268 * e.u, WHITE, 0, 0);
  f.hang(1, on(1466), 150 * e.u, 48 * e.u, BRASS, 0, 0);
  return f;
}

export const SCENES = { hero, bank, named, month, number, app, learn, rooms, banks, rings, line, cloud, lift, choice, card, rest: () => new Frame(), logo };
export type SceneName = keyof typeof SCENES;
/** Where the wall is wine instead of plaster. */
export const WALL: Partial<Record<SceneName, true>> = { cloud: true, lift: true, logo: true, card: true };
export { TODAY };
