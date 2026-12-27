"use client";

import { useEffect, useRef, useState } from "react";

/**
 * When a card may show a skeleton — the two thresholds from `kaarttoestanden.md`.
 *
 * - **Not before 200ms.** Most loads finish inside that, and a skeleton that appears and leaves
 *   inside a blink is a flash of layout for no information. Under the threshold the card simply
 *   keeps what it had.
 * - **At least 400ms once it is there.** Without a floor a slightly-slow load draws the skeleton
 *   and removes it two frames later, which reads as a glitch rather than as loading.
 *
 * And the part that is easy to miss: a REFRESH is not a first load. When the card already has
 * figures they stay, at reduced opacity — replacing them with a skeleton throws away something
 * the reader was in the middle of using, to say "hold on".
 *
 * Returns what to draw, not whether it is loading: `skeleton` for the first fill, `dimmed` for a
 * refresh over existing figures, and neither once the data is there.
 */
export function useSkeletonGate(isLoading: boolean, hasData: boolean) {
  const [showSkeleton, setShowSkeleton] = useState(false);
  const shownAt = useRef(0);
  const [showDim, setShowDim] = useState(false);
  const dimmedAt = useRef(0);

  useEffect(() => {
    // A refresh never draws a skeleton: the figures on screen are still true enough to read.
    if (!isLoading || hasData) {
      if (!showSkeleton) return;
      const held = Date.now() - shownAt.current;
      const remaining = Math.max(0, 400 - held);
      const timer = window.setTimeout(() => setShowSkeleton(false), remaining);
      return () => window.clearTimeout(timer);
    }
    // ARM THE THRESHOLD ONCE. `showSkeleton` is in the dependency list, so setting it re-ran this
    // effect, which armed a SECOND 200ms timer that re-stamped `shownAt` — and the 400ms floor was
    // then measured from t=400 instead of t=200. Every skeleton on the board was held 600ms, half
    // again as long as the rule it implements. Returning early once it is up leaves `shownAt` at
    // the moment the skeleton actually appeared.
    if (showSkeleton) return;
    const timer = window.setTimeout(() => {
      shownAt.current = Date.now();
      setShowSkeleton(true);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [isLoading, hasData, showSkeleton]);

  /* THE SAME TWO THRESHOLDS ON THE DIM. They were written for the skeleton, argued for in the
     note above, and the other branch of this hook had neither: `isLoading && hasData` dimmed on
     the frame the refetch started and undimmed on the frame it returned. A 50ms refresh faded
     the card and brought it back — the exact flash the 200ms threshold exists to prevent, on the
     branch beside it, and MORE visible than the skeleton's, because the figures stay on screen
     and change opacity under the reader's eye.

     Same shape as above, and it has to be a second pair of state and clock rather than a reuse
     of the first: a refresh never arms the skeleton at all (the effect returns before the timer),
     so there is no `shownAt` to measure a dim against. */
  const wantDim = isLoading && hasData;
  useEffect(() => {
    if (!wantDim) {
      if (!showDim) return;
      const held = Date.now() - dimmedAt.current;
      const timer = window.setTimeout(() => setShowDim(false), Math.max(0, 400 - held));
      return () => window.clearTimeout(timer);
    }
    if (showDim) return;
    const timer = window.setTimeout(() => {
      dimmedAt.current = Date.now();
      setShowDim(true);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [wantDim, showDim]);

  return {
    /* First fill, past the threshold: draw the skeleton.
       NOT `&& !hasData`. That extra term looked like a belt to the effect's braces and was
       actually a hole: the moment data arrives it flips false immediately, so the 400ms floor —
       the whole reason this hook keeps a clock — could never fire on the path it was written for.
       A load finishing at 250ms drew the skeleton for 50ms and took it away, which is the glitch
       the floor exists to prevent. The refresh case is already excluded above, where the effect
       returns before ever arming the timer. */
    skeleton: showSkeleton,
    /** A refresh over figures that are already there: keep them, at 60% — past 200ms, for 400ms. */
    dimmed: showDim,
  };
}
