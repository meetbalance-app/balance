import { useEffect, useRef } from 'react';
import type { UntangleCopy } from '../copy';
import { FREE } from '../page/example';
import type { Money } from '../page/money';
import { clamp, isStill } from '../page/scroll';
import { Frame, INK, mix, type Dial, type Disc, type Rgb } from './frame';
import { GOODS, SCENES, TODAY, WALL, householdOf, railOf, tallUnit, type Env, type SceneName } from './scenes';

/* THE MOBILE: one set of discs and wires in front of a wall, for the whole page. Every part of the
   page names the scene it hangs in (`data-scene`); this draws it, lets it swing, and keeps the words
   that belong to a disc (`data-disc`) on it. */

const wish = { pick: -1, cost: 0 };
let changed: (() => void) | null = null;
/** What the reader has bought in the part with the number: which of the five, or -1. */
export const setBuy = (pick: number, cost: number) => {
  Object.assign(wish, { pick, cost });
  changed?.();
};

export function Mobile({ u, money, today }: { u: UntangleCopy; money: Money; today: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if ((window as { __PRERENDER__?: boolean }).__PRERENDER__ || !ref.current) return;
    return start(ref.current, u, money, today);
  }, [u, money, today]);
  return (
    <div className="stage" ref={ref} aria-hidden="true">
      <i className="wall" /><i className="wall wall-wine" />
      <canvas className="stage-shade" /><canvas className="stage-mobile" />
    </div>
  );
}

/** A spring: where it is, how fast it goes. */
class Spring {
  x = 0;
  v = 0;
  to(target: number, pull: number, drag: number, dt: number) {
    this.v += ((target - this.x) * pull - this.v * drag) * dt;
    this.x += this.v * dt;
  }
}

/** `--col` of page.css at its widest, 440 px, over the 342 of the design. */
const ROOMY = 440 / 342;
const DIM: Rgb = [233, 217, 207];
const ease = (t: number) => t * t * t * (t * (t * 6 - 15) + 10);
const between = (a: number, b: number, k: number) => a + (b - a) * k;
const rgb = (c: Rgb, k = 1) => `rgb(${c[0] * k | 0},${c[1] * k | 0},${c[2] * k | 0})`;

interface Tied { el: HTMLElement; disc: number; place: string }
interface Part { scene: SceneName; el: HTMLElement; top: number; long: number; tied: Tied[]; hung: HTMLElement[]; words: HTMLElement | null; pin: HTMLElement | null; cursor: HTMLElement | null; fits?: { key: string; u: number } }

function start(root: HTMLElement, copy: UntangleCopy, money: Money, today: string): () => void {
  const [shade, canvas] = Array.from(root.querySelectorAll('canvas'));
  const walls = Array.from(root.querySelectorAll<HTMLElement>('.wall'));
  const [g, dark] = [canvas.getContext('2d'), shade.getContext('2d')];
  if (!g || !dark) { document.documentElement.classList.remove('staged'); return () => {}; }
  const still = isStill();
  // Under this there is no room for a mobile: a phone on its side reads the page as plain text.
  const low = window.matchMedia('(max-height: 440px)');
  const home = householdOf(copy, money.days);
  const tilt = Array.from({ length: 6 }, () => new Spring());
  const swing = Array.from({ length: 11 }, () => new Spring());
  const spin = Array.from({ length: 11 }, () => new Spring());
  const beam = new Spring();
  const buys = GOODS.map(() => 0);
  const landed = GOODS.map(() => false);
  let [W, H, dpr] = [1, 1, 1];
  let parts: Part[] = [];
  let [aside, value, over] = [0, FREE, 0];
  let last = performance.now();
  const born = last;
  let scroll = window.scrollY;
  let before = scroll;
  let frame = new Frame();
  let lastX: number[] = [];
  let veil = 1;
  let was = 0;
  const pointer = { x: 0, y: 0, vx: 0, on: false, lean: 0 };

  const measure = () => {
    parts = Array.from(document.querySelectorAll<HTMLElement>('[data-scene]')).map((el) => ({
      el, scene: el.dataset.scene as SceneName, top: el.getBoundingClientRect().top + window.scrollY, long: el.offsetHeight,
      tied: Array.from(el.querySelectorAll<HTMLElement>('[data-disc]')).map((t) => ({ el: t, disc: Number(t.dataset.disc), place: t.dataset.place ?? 'on' })),
      hung: Array.from(el.querySelectorAll<HTMLElement>('.hung')), words: el.querySelector<HTMLElement>('.act-words, .choice-foot'), pin: el.querySelector<HTMLElement>('[data-pin]'), cursor: el.querySelector<HTMLElement>('[data-cursor]'),
    }));
  };
  const resize = () => {
    const w = root.clientWidth;
    document.documentElement.classList.toggle('staged', !low.matches);
    if (low.matches) {
      delete document.documentElement.dataset.wall;
      parts.forEach(({ pin, hung, tied, cursor }) => {
        pin?.classList.remove('is-on');
        if (pin) delete pin.dataset.pin;
        [pin, cursor, ...hung, ...tied.map((x) => x.el)].forEach((el) => el?.removeAttribute('style'));
      });
      [canvas, shade, walls[1]].forEach((el) => { el.style.opacity = '0'; });
    }
    // As high as the parts are: a phone's own bar slides in and out, and that moves nothing.
    H = root.parentElement?.querySelector('[data-pin]')?.clientHeight || window.innerHeight;
    W = w;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    [canvas.width, canvas.height] = [Math.round(W * dpr), Math.round(canvas.clientHeight * dpr)];
    [shade.width, shade.height] = [Math.round(W / 4), Math.round(canvas.clientHeight / 4)];
    measure();
  };

  const face = (size: number) => { g.font = `200 ${size}px 'Hanken Grotesk', sans-serif`; };
  /** The figure, letter by letter, so that its spacing is ours in every browser. */
  const letters = (text: string, size: number) => {
    face(100);
    let x = 0;
    const list = Array.from(text, (c) => { const at = x; x += (g.measureText(c).width - 5.500) * size / 100; return { c, at }; });
    return { list, wide: x + 0.055 * size };
  };

  /** Lets what is bought come up from its word, and the beam go down under it. */
  const lay = (dt: number) => {
    const { pick, cost } = wish;
    buys.forEach((at, i) => {
      buys[i] = still ? Number(pick === i) : clamp(at + (pick === i ? dt / 1.5 : -dt / 0.9));
      const now = buys[i] > 0.92 && pick === i;
      if (now && !landed[i]) swing[3 + i].v += 0.22;
      landed[i] = now;
    });
    const load = pick >= 0 && landed[pick] ? cost : 0;
    const target = load ? Math.min(0.23, 0.02 + (load / FREE) * 0.21) : 0;
    if (still) beam.x = target; else beam.to(target, 13, 3.4, dt);
    const soft = (speed: number) => (still ? 1 : 1 - Math.exp(-dt * speed));
    aside += (Number(pick >= 0) - aside) * soft(2.8);
    const left = FREE - (pick >= 0 ? cost : 0);
    value += (left - value) * soft(3.4);
    if (Math.abs(left - value) < 0.6) value = left;
    over += (Number(left < 0) - over) * soft(3);
  };

  const move = (dt: number, t: number, speed: number) => {
    const push = clamp(speed / 4200, -0.6, 0.6);
    tilt.forEach((s, j) => s.to(0.009 * Math.sin(t * 0.45 + j * 1.7) + pointer.lean * 0.014 + push * 0.05, 7, 2.6, dt));
    swing.forEach((s, i) => {
      const d = frame.discs[i];
      const going = d && lastX[i] !== undefined ? (d.x - lastX[i]) / Math.max(dt, 0.004) / W : 0;
      s.to(0.009 * Math.sin(t * 0.6 + i * 1.3) - clamp(going * 0.2, -0.16, 0.16), 11, 2.6, dt);
      const free = d?.free ?? 1;
      // It goes back to facing us, whole turns not counted.
      const round = Math.round(spin[i].x / (Math.PI * 2)) * Math.PI * 2;
      spin[i].to(round + free * 0.42 * Math.sin(t * 0.3 + i * 1.9), 6, 2.4, dt);
    });
    if (pointer.on && Math.abs(pointer.vx) > 1) frame.discs.forEach((d, i) => {
      const reach = Math.hypot(d.x - pointer.x, d.y - pointer.y) / (d.r + 26);
      if (reach > 1) return;
      const wind = clamp(pointer.vx / 60, -1, 1) * (1.2 - reach);
      swing[i].v += wind * 0.1;
      spin[i].v += wind * 0.5;
    });
    pointer.vx *= Math.exp(-dt * 14);
  };

  const box = (what: string) => {
    const el = document.querySelector<HTMLElement>(what === 'app' ? '.show-frame' : what === 'line' ? '.show-line' : `[data-word="${what.slice(4)}"]`);
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return { x: b.left, y: b.top, w: b.width, h: b.height };
  };

  /** Above the words: a tall window's mobile is as large as the room there is, as wide as the words at most. */
  const unitOf = (part: Part, env: Env) => {
    if (env.wide || !part.words || part.scene === 'app') { part.hung.forEach((el) => el.style.removeProperty('--u')); return env.u; }
    const key = `${W} ${H} ${part.words.offsetTop}`;
    if (part.fits?.key === key) return part.fits.u;
    const { u } = env;
    part.hung.forEach((el) => el.style.setProperty('--u', `${u}px`));
    const f = SCENES[part.scene]({ ...env, t: 0, p: 1, tilt: env.tilt.map(() => 0), swing: env.swing.map(() => 0) });
    const under = (i: number) => Math.max(0, ...part.tied.filter((x) => x.disc === i && x.place === 'fixed').map((x) => (f.labels[i]?.gap || 16) + x.el.offsetHeight));
    const low = Math.max(f.cursor?.y ?? 0, f.ring ? f.ring.y + f.ring.r : 0, ...Array.from(f.discs, (d, i) => (d ? d.y + d.r + under(i) : 0)));
    const fit = (u * (part.words.offsetTop - 18 - env.rail)) / (low - env.rail);
    part.fits = { key, u: Math.max(u * 0.4, Math.min(Math.max(u, Math.min(W / 390, ROOMY)), fit)) };
    part.hung.forEach((el) => el.style.setProperty('--u', `${part.fits!.u}px`));
    return part.fits.u;
  };

  const draw = (now: number) => {
    const real = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (low.matches) return;
    const t = still ? 2 : (now - born) / 1000;
    scroll = still ? window.scrollY : scroll + (window.scrollY - scroll) * (1 - Math.exp(-real * 6.5));
    if (!still) { move(real, t, real > 0 ? (scroll - before) / real : 0); }
    before = scroll;
    // A chapter further off is not scrolled through: the mobile fades, and is there.
    if (Math.abs(window.scrollY - scroll) > H * 1.7) { scroll = window.scrollY; before = scroll; veil = 0; }
    veil = Math.min(1, veil + real / 0.7);
    canvas.style.opacity = String(ease(veil));
    const wide = W > H * 0.95 && W >= 820;
    lay(real);
    pointer.lean += ((pointer.on ? (pointer.x / W) * 2 - 1 : 0) - pointer.lean) * (1 - Math.exp(-real * 1.8));

    const vh = window.innerHeight;
    let i = 0;
    while (i < parts.length - 1 && scroll >= parts[i + 1].top) i++;
    const [from, next] = [parts[i], parts[i + 1]];
    if (!from) return;
    let k = next ? clamp((scroll - next.top + vh) / vh) : 0;
    if (still) { k = Math.round(k); veil = 1; }
    // Everything hangs in its place a little before the words are there.
    const go = clamp(k / 0.86);
    const unit = wide ? Math.min(W / 1440, H / 900) : tallUnit(W, H);
    const text = money.whole(value);
    const env: Env = {
      W, H, wide, u: unit, rail: railOf(H, unit), t, p: 0, tilt: tilt.map((s) => s.x), swing: swing.map((s) => s.x), beam: beam.x, home, buys, aside, drop: 0,
      figureWidth: (size) => letters(text, size).wide, box,
    };
    const through = (part: Part) => (still ? 1 : clamp((scroll - part.top) / Math.max(1, part.long - vh)));
    const scene = (part: Part) => SCENES[part.scene]({ ...env, u: unitOf(part, env), p: through(part) });
    // The app is a picture on the page: it is let down and drawn up with the rest.
    const picture = (part: Part, y: number) => { if (part.scene !== 'app') return; env.drop = y * H; part.pin?.style.setProperty('--drop', `${y * H}px`); };
    picture(from, -1.05 * ease(clamp(go * 1.12)));
    if (next) picture(next, -1.05 * (1 - ease(clamp(go * 1.12 - 0.12))));
    const a = scene(from);
    const b = next && k > 0 ? scene(next) : a;
    frame = next && k > 0 ? mix(a, b, go, H) : a;
    // At first everything is let down from above.
    const birth = still ? 1 : clamp((now - born - 150) / 3000);
    if (birth < 1) frame = mix(new Frame(), frame, birth, H);
    lastX = frame.discs.map((d) => d.x);

    const wallOf = (part: Part | undefined) => (part && WALL[part.scene] ? 1 : 0);
    // The wine runs out from the disc over the whole wall, and draws back into it.
    const wine = between(wallOf(from), wallOf(next ?? from), ease(clamp((k - 0.26) / 0.5)));
    const spread = veil < 1 ? wine > 0.5 ? 1 : 0 : wine;
    const [cx, cy] = frame.discs[1] ? [frame.discs[1].x, frame.discs[1].y] : [W / 2, H * 0.3];
    walls[1].style.clipPath = veil < 1 || spread >= 1 ? 'none' : `circle(${(spread * Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy)) * 1.02).toFixed(1)}px at ${cx.toFixed(1)}px ${cy.toFixed(1)}px)`;
    walls[1].style.opacity = String(veil < 1 ? between(was, spread, ease(veil)) : spread > 0 ? 1 : 0);
    if (veil >= 1) was = wine > 0.5 ? 1 : 0;
    const wall = wine > 0.5 ? 'wine' : 'plaster';
    if (document.documentElement.dataset.wall !== wall) document.documentElement.dataset.wall = wall;
    shade.style.opacity = String((0.17 + wine * 0.25) * ease(veil));
    paint(frame, unit, wine, text, dark, shade.width / W, true);
    paint(frame, unit, wine, text, g, dpr, false);
    words(from, (1 - ease(clamp(k / 0.24))) * ease(veil), frame, a, -1);
    if (next) words(next, ease(clamp((k - 0.8) / 0.2)) * ease(veil), frame, b, 1);
    parts.forEach((part) => { if (part !== from && part !== next) hide(part); });
  };

  const stand = (part: Part, shown: number, way: number) => {
    const { pin } = part;
    if (!pin) return;
    const seen = shown.toFixed(3);
    if (pin.dataset.pin === seen) return;
    pin.dataset.pin = seen;
    pin.style.setProperty('--in', seen);
    pin.style.setProperty('--rise', `${((1 - shown) * way * 26).toFixed(1)}px`);
    pin.classList.toggle('is-on', shown > 0.5);
  };
  const hide = (part: Part) => {
    stand(part, 0, 1);
    if (part.scene === 'app') part.pin?.style.setProperty('--drop', '-200vh');
    part.hung.forEach((el) => { if (el.style.visibility !== 'hidden') el.style.visibility = 'hidden'; });
  };
  const words = (part: Part, shown: number, f: Frame, own: Frame, way: number) => {
    stand(part, shown, way);
    part.hung.forEach((el) => { el.style.visibility = shown > 0.01 ? 'visible' : 'hidden'; el.style.opacity = String(shown); });
    if (shown <= 0.01) return;
    for (const { el, disc, place } of part.tied) {
      const d = f.discs[disc];
      if (!d || !own.discs[disc]) { el.style.opacity = '0'; continue; }
      const label = own.labels[disc];
      const how = place === 'fixed' ? 'under' : label?.place ?? place;
      const turned = Math.abs(Math.cos(spin[disc].x + (d.turn ?? 0)));
      if (how === 'on') {
        el.style.transform = `translate(${d.x}px,${d.y}px) translate(-50%,-50%) rotate(${d.lean * 0.7}rad) scaleX(${Math.max(0.01, turned)})`;
        el.style.opacity = String((label?.o ?? 1) * (turned > 0.1 ? 1 : 0));
      } else if (how === 'start') {
        el.style.transform = `translate(${d.x - d.r}px,${d.y + (label?.gap ?? 0)}px)`;
        el.style.opacity = String(label?.o ?? 1);
      } else {
        const gap = label?.gap || 16;
        el.style.transform = how === 'under' ? `translate(${d.x}px,${d.y + d.r + gap}px) translate(-50%,0)` : `translate(${d.x + d.r + gap}px,${d.y}px) translate(0,-50%)`;
        el.style.opacity = String(label?.o ?? 1);
      }
      el.dataset.at = how;
    }
    if (part.cursor && own.cursor) {
      part.cursor.style.transform = `translate(${own.cursor.x}px,${own.cursor.y}px) translate(${W > H * 0.95 && W >= 820 ? '-50%' : '0'},-100%)`;
      const { day } = own.cursor;
      if (part.cursor.dataset.cursor !== String(day)) {
        part.cursor.dataset.cursor = String(day);
        part.cursor.children[0].textContent = money.date(day) + (day === TODAY ? `, ${today}` : '');
        part.cursor.children[1].textContent = money.whole(home.balance[day - 1]);
      }
    }
  };

  const dialOn = (d: Disc, { day, days, o }: Dial, rx: number, unit: number, c: CanvasRenderingContext2D) => {
    const spot = (n: number, r: number) => { const a = ((n - 1) / days) * Math.PI * 2 - Math.PI / 2; return [d.x + Math.cos(a) * rx * r, d.y + Math.sin(a) * d.r * r] as const; };
    c.lineWidth = Math.max(1, 1.5 * unit);
    c.strokeStyle = rgb([90, 20, 36]);
    for (let n = 1; n <= days; n++) {
      c.globalAlpha = o * (n <= day + 0.01 ? 1 : 0.24);
      c.beginPath();
      c.moveTo(...spot(n, 0.875));
      c.lineTo(...spot(n, 0.93));
      c.stroke();
    }
    c.globalAlpha = o;
    c.fillStyle = rgb([201, 168, 108]);
    c.beginPath();
    c.arc(...spot(day, 0.9), d.r * 0.036, 0, Math.PI * 2);
    c.fill();
  };

  const paint = (f: Frame, unit: number, wine: number, text: string, c: CanvasRenderingContext2D, scale: number, shadow: boolean) => {
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, W, canvas.clientHeight);
    const near = W < 820 ? 0.6 : 1;
    if (shadow) {
      // Only what has a face throws a shadow, further off the larger it is.
      c.fillStyle = wine > 0.5 ? '#0c0003' : '#2a1016';
      f.discs.forEach((d, i) => {
        if (!d || d.r < 0.5) return;
        c.globalAlpha = 1 - (d.open ?? 0);
        c.beginPath();
        c.ellipse(d.x + d.r * 0.2 + 12 * unit * near, d.y + d.r * 0.34 + 20 * unit * near, d.r * Math.max(0.05, Math.abs(Math.cos(spin[i].x + (d.turn ?? 0)))), d.r, 0, 0, Math.PI * 2);
        c.fill();
      });
      c.globalAlpha = 1;
      return;
    }
    const thin = (w: number) => Math.max(1, w * Math.min(1.3, unit * (W < 820 ? 0.85 : 1)));
    const ink = rgb([0, 1, 2].map((j) => between(INK[j], DIM[j], wine)) as unknown as Rgb);
    c.lineCap = 'round';
    c.lineJoin = 'round';
    c.strokeStyle = ink;
    for (const w of f.wires) {
      if (!w || w.o < 0.01) continue;
      c.globalAlpha = w.o;
      c.lineWidth = thin(w.w);
      c.beginPath();
      c.moveTo(w.p[0], w.p[1]);
      const end = Math.round((w.part ?? 1) * (w.p.length / 2)) * 2;
      for (let i = 2; i < end; i += 2) c.lineTo(w.p[i], w.p[i + 1]);
      c.stroke();
    }
    c.globalAlpha = 1;
    if (f.ring && f.ring.sweep > 0.001) {
      c.lineWidth = thin(f.ring.w);
      c.strokeStyle = rgb([90, 20, 36]);
      for (const side of [1, -1]) {
        c.beginPath();
        c.arc(f.ring.x, f.ring.y, f.ring.r, -Math.PI / 2, -Math.PI / 2 + side * Math.PI * f.ring.sweep, side < 0);
        c.stroke();
      }
    }
    f.discs.forEach((d, i) => {
      if (!d || d.r < 0.5 || d.y + d.r < -60) return;
      const a = spin[i].x + (d.turn ?? 0);
      const rx = Math.max(1, d.r * Math.abs(Math.cos(a)));
      const open = d.open ?? 0;
      c.beginPath();
      c.ellipse(d.x, d.y, rx, d.r, d.lean * 0.7, 0, Math.PI * 2);
      if (open > 0) { c.fillStyle = '#e7e6e3'; c.fill(); c.strokeStyle = rgb(d.c); c.lineWidth = thin(1.5); c.stroke(); }
      c.globalAlpha = 1 - open;
      c.fillStyle = rgb(d.c);
      c.fill();
      const light = c.createLinearGradient(d.x - rx * 0.7, d.y - d.r * 0.7, d.x + rx * 0.7, d.y + d.r * 0.7);
      light.addColorStop(0, 'rgba(255,255,255,.13)');
      light.addColorStop(0.6, 'rgba(255,255,255,0)');
      light.addColorStop(1, 'rgba(32,8,16,.08)');
      c.fillStyle = light;
      c.fill();
      if (d.dial && d.dial.o > 0.01) dialOn(d, d.dial, rx, unit, c);
      c.globalAlpha = 1;
    });
    if (f.figure) {
      const { x, y, size } = f.figure;
      const { list, wide } = letters(text, size);
      c.font = `200 ${size}px 'Hanken Grotesk', sans-serif`;
      c.fillStyle = rgb([0, 1, 2].map((j) => between(INK[j], [150, 30, 52][j], over)) as unknown as Rgb);
      c.textAlign = 'left';
      c.globalAlpha = f.figure.o ?? 1;
      for (const { c: letter, at } of list) c.fillText(letter, x - wide / 2 + at, y);
      c.globalAlpha = 1;
    }
  };

  let id = 0;
  let queued = 0;
  const later = () => { cancelAnimationFrame(queued); queued = requestAnimationFrame(draw); };
  const loop = (now: number) => { draw(now); id = requestAnimationFrame(loop); };
  const onResize = () => { resize(); if (still) later(); };
  const onMove = (e: PointerEvent) => {
    pointer.vx = pointer.on ? pointer.vx * 0.5 + (e.clientX - pointer.x) * 0.5 : 0;
    [pointer.x, pointer.y, pointer.on] = [e.clientX, e.clientY, true];
  };
  const onDown = (e: PointerEvent) => frame.discs.forEach((d, i) => {
    if (Math.hypot(d.x - e.clientX, d.y - e.clientY) > d.r) return;
    const side = e.clientX < d.x ? 1 : -1;
    spin[i].v += side * 9;
    swing[i].v += side * 0.3;
    tilt.forEach((s) => { s.v += side * 0.06; });
  });
  // The parts stand on top of each other, so what gets the focus has to be scrolled to.
  const onFocus = (e: FocusEvent) => {
    if (low.matches) return;
    const part = parts.find((x) => x.pin?.contains(e.target as Node));
    if (part && !part.pin?.classList.contains('is-on')) window.scrollTo({ top: part.top + Math.min(40, part.long / 4), behavior: 'instant' });
  };
  const onLeave = () => { pointer.on = false; };
  const watch = new ResizeObserver(() => { measure(); if (still) later(); });
  watch.observe(document.body);
  window.addEventListener('resize', onResize);
  document.addEventListener('focusin', onFocus);
  resize();
  document.fonts.load("200 100px 'Hanken Grotesk'").then(() => { if (still) later(); }).catch(() => {});
  if (still) {
    changed = later;
    window.addEventListener('scroll', later, { passive: true });
    later();
  } else {
    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerdown', onDown, { passive: true });
    document.documentElement.addEventListener('pointerleave', onLeave);
    id = requestAnimationFrame(loop);
  }
  return () => {
    cancelAnimationFrame(id);
    cancelAnimationFrame(queued);
    watch.disconnect();
    document.removeEventListener('focusin', onFocus);
    changed = null;
    window.removeEventListener('resize', onResize);
    window.removeEventListener('scroll', later);
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerdown', onDown);
    document.documentElement.removeEventListener('pointerleave', onLeave);
  };
}
