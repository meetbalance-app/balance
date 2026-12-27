import { useEffect, useRef } from 'react';

/* The hero's sign — the two-circle mark with the month's free-to-spend as a gold level.
 *
 * Ported from the delivered component (`balance-landing-hero`, 7 September 2026) with the
 * geometry, palette and timing unchanged. Her own note, kept because it is the reason the loop
 * looks still rather than repeating: "Seamless 18 s loop: every term has a period dividing 18, so
 * the motion closes on itself." Geometry in CSS px on a 620×700 canvas: big ring centre (310,420)
 * R=170, small ring r=89, gap 50, stroke 3.
 *
 * The gold is the share of the month still free to spend, and the surface stays LEVEL while the
 * sign rocks — that is the whole idea of the mark, so the tilt is applied to the rings only and
 * never to the liquid.
 *
 * Motion is off entirely under `prefers-reduced-motion`: one static frame at the final level, not
 * a slower loop. A slower loop is still motion.
 */

const W = 620;
const H = 700;
/** The drawn height, so callers can align to the canvas's bottom edge without a magic number. */
export const SIGN_HEIGHT = H;

/** Hers, verbatim. `level` is the share of the month still free to spend. */
const C = { cx: 310, cy: 420, R: 170, r: 89, gap: 50, sw: 3, level: 0.62 };

const P = {
  glass: '#F7F4EF',
  ring: '#8C8175', //  = --c-text-subtle in the app
  top: '#E2C78C',
  mid: '#C2A16A',
  bot: '#8F7340',
  men: 'rgba(255,245,220,.9)',
};

export function HeroSign({ level = C.level, still = false }: { level?: number; still?: boolean }) {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const g = cv.getContext('2d');
    if (!g) return;

    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = W * dpr;
    cv.height = H * dpr;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);

    const c = { t: 0, th: 0, w: 0, phi: 0, breath: 0 };

    const draw = () => {
      const fill =
        level * (1 - Math.pow(1 - Math.min(1, c.t / 2.6), 3)) + 0.008 * c.breath; // fills over 2.6 s
      const Ri = C.R - C.sw / 2;
      const ys = C.cy + Ri * (1 - 2 * fill);

      g.clearRect(0, 0, W, H);
      g.fillStyle = P.glass;
      g.beginPath();
      g.arc(C.cx, C.cy, Ri, 0, 7);
      g.fill();

      g.save();
      g.beginPath();
      g.arc(C.cx, C.cy, Ri, 0, 7);
      g.clip();
      const amp = 1.2 + 3.5 * Math.min(1, Math.abs(c.w) * 6);
      const k = (2 * Math.PI) / 18;
      const surf = (x: number) =>
        ys +
        Math.tan(c.phi) * (x - C.cx) +
        amp * Math.sin(x / 42 + k * 5 * c.t) +
        amp * 0.4 * Math.sin(x / 19 - k * 9 * c.t);
      const x0 = C.cx - Ri - 4;
      const x1 = C.cx + Ri + 4;
      g.beginPath();
      g.moveTo(x0, surf(x0));
      for (let x = x0 + 4; x <= x1; x += 4) g.lineTo(x, surf(x));
      g.lineTo(x1, C.cy + Ri + 4);
      g.lineTo(x0, C.cy + Ri + 4);
      g.closePath();
      const lg = g.createLinearGradient(0, ys - 10, 0, C.cy + Ri);
      lg.addColorStop(0, P.top);
      lg.addColorStop(0.45, P.mid);
      lg.addColorStop(1, P.bot);
      g.fillStyle = lg;
      g.fill();
      g.beginPath();
      g.moveTo(x0, surf(x0));
      for (let x = x0 + 4; x <= x1; x += 4) g.lineTo(x, surf(x));
      g.strokeStyle = P.men;
      g.lineWidth = 1.5;
      g.stroke();
      g.restore();

      g.save();
      g.translate(C.cx, C.cy);
      g.rotate(c.th);
      g.lineWidth = C.sw;
      g.strokeStyle = P.ring;
      g.beginPath();
      g.arc(0, 0, C.R, 0, 7);
      g.stroke();
      const sy = -(C.R + C.gap + C.r) + 5 * c.breath;
      g.fillStyle = P.glass;
      g.beginPath();
      g.arc(0, sy, C.r - C.sw / 2, 0, 7);
      g.fill();
      g.beginPath();
      g.arc(0, sy, C.r, 0, 7);
      g.stroke();
      g.restore();
    };

    // `still` is for the share card, which is a SCREENSHOT: a running loop would be caught at
    // whatever frame the shot happened to land on, and the card would then differ from itself
    // between two runs — which the og-drift gate compares byte for byte.
    const reduced =
      typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (still || reduced) {
      c.t = 99; // past the 2.6 s fill-in, so the level is final and nothing moves
      draw();
      return;
    }

    let raf = 0;
    let last = performance.now();
    const step = (dt: number) => {
      c.t += dt;
      const T = 18;
      const w1 = (2 * Math.PI) / (T / 2);
      const w2 = (2 * Math.PI) / (T / 4);
      const d = Math.PI / 180;
      c.th = 3.2 * d * Math.sin(w1 * c.t) + 1.1 * d * Math.sin(w2 * c.t + 1.2);
      c.w = 3.2 * d * w1 * Math.cos(w1 * c.t) + 1.1 * d * w2 * Math.cos(w2 * c.t + 1.2);
      c.phi = -0.55 * c.w; // the gold surface leans against the motion
      c.breath = Math.sin((2 * Math.PI * c.t) / T);
      draw();
    };
    const loop = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      step(dt);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [level, still]);

  return (
    <canvas
      ref={ref}
      width={W}
      height={H}
      aria-hidden="true"
      style={{ display: 'block', width: '100%', maxWidth: W, height: 'auto' }}
    />
  );
}
