import React, { useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import App, { OgCard } from './App';
import { COPY, type Locale } from './copy';
import { settle } from './page/glide';
import { isStill } from './page/scroll';
import { loadUmami } from './umami';
import './styles.css';
import './page.css';
import Lenis from 'lenis';

// The build-time prerenderer sets this before the app loads (scripts/prerender.mjs) so
// animations/smooth-scroll are skipped and the captured HTML is the final visible state.
const isPrerender = typeof window !== 'undefined' && (window as { __PRERENDER__?: boolean }).__PRERENDER__;

/* Locale from the path: '/', '/nl/', '/de/'. The legal pages use their own entry
   (legal-main.tsx), so main.tsx only ever runs on the home routes. */
function localeFromPath(): Locale {
  const p = window.location.pathname;
  if (p.startsWith('/de')) return 'de';
  if (p.startsWith('/nl')) return 'nl';
  return 'en';
}

function SmoothScroll({ children }: { children: React.ReactNode }) {
  useEffect(() => {
    if (isPrerender) return; // no smooth-scroll side effects during capture
    // Wheel-smoothing is motion the reader did not ask for: it keeps moving after the gesture
    // stops. Under `prefers-reduced-motion` the browser's own instant scroll is the final state.
    if (isStill()) return;
    const lenis = new Lenis({ lerp: 0.1, duration: 1.5, smoothWheel: true });
    const unsettle = settle(lenis);
    // The page behind an open card stands still. `toggle` does not bubble, so it is caught on the way down.
    const hold = (e: Event) => {
      if (!(e.target as Element).hasAttribute('popover')) return;
      if ((e as ToggleEvent).newState === 'open') lenis.stop();
      else lenis.start();
    };
    document.addEventListener('toggle', hold, true);
    /* Lenis was driven by GSAP's ticker, and the reveals were kept in step with
       `ScrollTrigger.update` on every Lenis scroll. Neither is needed now: rAF is the
       ticker GSAP's was wrapping, and IntersectionObserver reads the real scroll
       position itself — Lenis animates native scrollTop, so there is nothing to keep
       in sync and nothing that can fire early. */
    let frame = 0;
    const raf = (time: number) => {
      lenis.raf(time);
      frame = requestAnimationFrame(raf);
    };
    frame = requestAnimationFrame(raf);
    return () => {
      cancelAnimationFrame(frame);
      unsettle();
      document.removeEventListener('toggle', hold, true);
      lenis.destroy();
    };
  }, []);

  return <>{children}</>;
}

/* THE PREFERRED-LOCALE REDIRECT IS NOT HERE ANY MORE, and that is the whole point: it now runs
   from an inline script at the top of index.html, before anything paints. Sitting in this bundle
   it could not fire until the bundle had loaded — measured at 13 seconds of English on a slow
   connection. Nothing replaces it here; by the time this file runs, the decision is made. */
{
  const locale = localeFromPath();
  // /?og renders just the static Open Graph card (no smooth-scroll / animation), so
  // scripts/gen-og-image.mjs can screenshot it per locale at a stable 1200×630.
  const isOg = new URLSearchParams(window.location.search).has('og');
  const root = document.getElementById('root')!;
  const tree = isOg ? (
    <OgCard copy={COPY[locale] ?? COPY.en} locale={locale} />
  ) : (
    <SmoothScroll>
      <App locale={locale} />
    </SmoothScroll>
  );
  // The build-time prerender fills #root so crawlers + first paint get the full copy;
  // the client then re-renders the same tree with createRoot. We deliberately do NOT
  // hydrateRoot: the prerender is a captured client-render (no SSR text-delimiter
  // markers), which hydration rejects. createRoot commits the identical tree in one
  // pass — no visible flash, fully interactive. True hydration would need a
  // renderToString SSR build, which is out of scope here.
  // The mobile hangs the words on its discs (page.css, `.staged`); without a canvas they stay in the text.
  if (!isPrerender) document.documentElement.classList.add('staged');
  loadUmami();
  createRoot(root).render(tree);
}
