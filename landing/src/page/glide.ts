/* Moving down the page. The parts lie on top of each other, and between two of them everything is on
   its way: a reader who stops there is taken to the nearer part, in the direction they were going. */

import type Lenis from 'lenis';

let lenis: Lenis | null = null;

const parts = () => Array.from(document.querySelectorAll<HTMLElement>('[data-scene]')).map((el) => ({ scene: el.dataset.scene, top: el.getBoundingClientRect().top }));
const soft = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);

const glideTo = (top: number, seconds = 1.4) => {
  if (lenis) lenis.scrollTo(top, { duration: seconds, easing: soft });
  else window.scrollTo({ top });
};

/** One step on: to the next part, or a screen further in a long one. */
export const next = () => {
  const vh = window.innerHeight;
  const ahead = parts().find((p) => p.top > 8)?.top ?? vh;
  glideTo(window.scrollY + (ahead < vh * 1.55 ? ahead : Math.min(vh * 0.7, ahead - vh)), 1.7);
};

export function settle(on: Lenis): () => void {
  lenis = on;
  let timer = 0;
  let down = true;
  let held = false;
  const rest = () => {
    if (held || !document.documentElement.classList.contains('staged')) return;
    const list = parts();
    const vh = window.innerHeight;
    const i = list.findIndex((p) => p.top > 1 && p.top < vh - 1);
    // Plain text scrolls as text does.
    if (i < 1 || list[i].scene === 'rest' || list[i - 1].scene === 'rest') return;
    const { top } = list[i];
    const gone = 1 - top / vh;
    const on = down ? gone > 0.12 : gone > 0.88;
    glideTo(window.scrollY + (on ? top : top - vh), 0.5 + 0.9 * (on ? 1 - gone : gone));
  };
  const wait = () => { window.clearTimeout(timer); timer = window.setTimeout(rest, 170); };
  const moved = ({ direction }: Lenis) => { if (direction) down = direction > 0; wait(); };
  const hold = () => { held = true; };
  const free = () => { held = false; wait(); };
  on.on('scroll', moved);
  window.addEventListener('touchstart', hold, { passive: true });
  window.addEventListener('touchend', free, { passive: true });
  window.addEventListener('touchcancel', free, { passive: true });
  return () => {
    lenis = null;
    window.clearTimeout(timer);
    window.removeEventListener('touchstart', hold);
    window.removeEventListener('touchend', free);
    window.removeEventListener('touchcancel', free);
  };
}
