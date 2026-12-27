"use client";

import { useEffect } from "react";

/**
 * iOS-safe body scroll lock.
 *
 * Strategy: do NOT mutate body.style.position.
 *
 * Setting `position: fixed` on the body causes iOS Safari/PWA to reposition
 * `position: fixed` children (like FAB buttons) relative to the body box
 * instead of the viewport, making them visually drift when the lock is
 * applied or removed.  The only reliable fix is to never touch body position.
 *
 * Instead:
 *  - `touchmove.preventDefault()` blocks iOS rubber-band / scroll gestures
 *    without moving anything in the DOM.
 *  - `overflow: hidden` on html + body blocks wheel/keyboard scroll on desktop.
 *
 * Because we never change the scroll position, there is nothing to restore on
 * cleanup — no window.scrollTo, no frame-timing issues, no jitter.
 */
export function useBodyScrollLock(active: boolean): void {
  useEffect(() => {
    if (!active) return;

    // Block touch-driven scroll (iOS rubber-band / overscroll), but allow
    // scrolling inside elements that have their own scrollable content
    // (e.g. the content panel of a modal/drawer).
    const preventTouchMove = (e: TouchEvent) => {
      let el = e.target as HTMLElement | null;
      while (el && el !== document.documentElement) {
        const style = window.getComputedStyle(el);
        const overflow = style.overflowY;
        if ((overflow === "auto" || overflow === "scroll") && el.scrollHeight > el.clientHeight) {
          return; // inside a scrollable container — let it scroll
        }
        el = el.parentElement;
      }
      e.preventDefault();
    };
    document.addEventListener("touchmove", preventTouchMove, { passive: false });

    /* THE WIDTH THE SCROLLBAR WAS USING, measured BEFORE it is taken away.
       `innerWidth - clientWidth` is the classic bar's real width and it is 0 where the browser
       uses overlay scrollbars, so this costs nothing on those. It has to be read first: one line
       further down there is no scrollbar left to measure. */
    const bar = window.innerWidth - document.documentElement.clientWidth;

    // Block wheel / keyboard scroll (desktop)
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";

    /* AND GIVE BACK THE TEN PIXELS IT TOOK — the owner's report of 12 September 2026: *"dan
       verschuift de hele header een paar pixels naar rechts en direct daarna weer terug"*, and
       *"ik zie dan de scrollbar verdwijnen op de geblurede achtergrond. dus dat is het."*

       `globals.css` styles `::-webkit-scrollbar` with a width, which opts Chrome out of overlay
       scrollbars — so on every desktop the bar takes ten real pixels. Hiding the overflow returns
       them to the content box, the page gets ten pixels wider, and a centred 1300px container
       moves right by five. Padding the body by exactly what was lost keeps the content box the
       size it already was, so nothing moves.

       `scrollbar-gutter: stable` on `html` does not cover this case in Chrome: with the root's
       overflow hidden there is no scrollbar for it to reserve a gutter beside. It still earns its
       place for the browsers that do honour it, and it is what the navigation fix rests on.

       PADDING RATHER THAN A WIDTH so nothing about the layout changes: the body keeps its box and
       loses ten pixels of usable width, which is precisely what the scrollbar was doing. */
    const padWas = document.body.style.paddingRight;
    if (bar > 0) document.body.style.paddingRight = `${bar}px`;

    return () => {
      document.removeEventListener("touchmove", preventTouchMove);
      document.body.style.overflow = "";
      document.documentElement.style.overflow = "";
      document.body.style.paddingRight = padWas;
      // No scroll position to restore — we never moved it.
    };
  }, [active]);
}
