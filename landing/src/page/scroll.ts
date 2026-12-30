/* One listener for everything on the page that follows the scroll. Each reader gets called once per
   frame at most, and only after something moved. */

type Reader = () => void;
const readers = new Set<Reader>();
let queued = false;

const run = () => {
  queued = false;
  readers.forEach((read) => read());
};
const queue = () => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(run);
};

export function onScroll(read: Reader): () => void {
  if (readers.size === 0) {
    window.addEventListener('scroll', queue, { passive: true });
    window.addEventListener('resize', queue);
  }
  readers.add(read);
  read();
  return () => {
    readers.delete(read);
    if (readers.size > 0) return;
    window.removeEventListener('scroll', queue);
    window.removeEventListener('resize', queue);
  };
}

export const clamp = (n: number, low = 0, high = 1) => Math.min(high, Math.max(low, n));

/** The build's own render, or a reader who asked for less motion: everything stands at its end. */
export const isStill = () =>
  typeof window === 'undefined' ||
  !!(window as { __PRERENDER__?: boolean }).__PRERENDER__ ||
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The tall window of page.css, the mobile above and the words below it. The build's own render is not one. */
export const isTall = () =>
  typeof window !== 'undefined' &&
  !(window as { __PRERENDER__?: boolean }).__PRERENDER__ &&
  window.matchMedia('(max-aspect-ratio: 95/100), (max-width: 819px)').matches;
