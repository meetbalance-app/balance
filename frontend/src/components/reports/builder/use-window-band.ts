"use client";

import { useEffect, useState } from "react";

import { bandOf, type WindowBand } from "./report-paper";

/**
 * Her four widths (§28), read from the window rather than from a breakpoint class.
 *
 * WHY NOT TAILWIND'S BREAKPOINTS. Her thresholds are 1180 · 1400 · 1706, and none of them is one of
 * ours — they are not taste, they are the arithmetic of a 794px sheet beside a 272px library and a
 * 308px inspector lane. And the shell has to know which band it is IN, not merely paint
 * differently: at ≥1180 the lane is reserved and the inspector floats over the margin; below it the
 * reservation is dropped and the inspector becomes a strip at the foot of the window. That is a
 * different tree, not a different class.
 *
 * Server-rendered first paint gets `normal`: it is the band that reserves the lane and collapses
 * nothing, so the first frame never shows a sheet under an inspector.
 */
export function useWindowBand(): { band: WindowBand; width: number } {
  /* `clientWidth`, not `innerWidth`: the scrollbar is not usable width, and this number is used to
     size the shell in pixels. A vw-based full-bleed overflows by exactly the scrollbar. */
  const [width, setWidth] = useState(1440);

  useEffect(() => {
    /* A ZERO IS NOT A NARROW WINDOW, IT IS NO MEASUREMENT. `clientWidth` is 0 in a document that
       has not been laid out — a hidden iframe, a detached render, jsdom — and collapsing the
       chrome on that reading would answer "how wide is the window" with "there is no window".
       Falling back to `innerWidth` and then to the server's own default keeps the first frame the
       band that hides nothing. */
    const read = () => setWidth(document.documentElement.clientWidth || window.innerWidth || 1440);
    read();
    window.addEventListener("resize", read);
    return () => window.removeEventListener("resize", read);
  }, []);

  return { band: bandOf(width), width };
}
