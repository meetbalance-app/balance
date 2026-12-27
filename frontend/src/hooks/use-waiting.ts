"use client";

import { useEffect, useRef, useState } from "react";

/**
 * A button that is waiting — her v4.10 ruling, with the card's own two thresholds.
 *
 * THE RULE. `knop.laden` said "er is geen knop in dit ontwerp die op iets wacht". That was wrong
 * for the panels, and she said so: every panel Save waits. But the objection that produced the
 * fix was sharper than the gap — **two languages for one wait**. A spinner on the button and a
 * skeleton on the card describe the same second in two vocabularies, and one of them is a shape
 * that appears nowhere else in a product with no other circular motion.
 *
 * So the button keeps its label and its width, and its ground carries the skeleton shimmer.
 *
 * THE TIMING is the card's, and it is the reason this is a hook rather than a class name:
 *
 *  - **nothing before 200ms.** Most saves return inside that, and a shimmer that appears and
 *    leaves inside a blink is a flash of movement carrying no information.
 *  - **at least 400ms once it is there.** Without a floor a slightly-slow save starts the
 *    shimmer and stops it two frames later, which reads as a glitch rather than as work.
 *
 * Same numbers as `useSkeletonGate`, deliberately: one wait, one language, one pair of
 * thresholds. They are not shared through one hook because the card gate also has to decide
 * between a first fill and a refresh, which a button never does.
 */
export function useWaiting(pending: boolean): boolean {
  const [waiting, setWaiting] = useState(false);
  const shownAt = useRef(0);

  useEffect(() => {
    if (pending) {
      // ARM ONCE. `waiting` is in the dependency list, so setting it re-ran this effect and armed
      // a second 200ms timer over the top of the first — harmless in what it sets and not
      // harmless in what it stamps, which is the clock the floor below is measured from.
      if (waiting) return;
      const timer = window.setTimeout(() => {
        shownAt.current = Date.now();
        setWaiting(true);
      }, 200);
      return () => window.clearTimeout(timer);
    }
    if (!waiting) return;
    /* AT LEAST 400ms, counted from when the shimmer APPEARED — not 400ms more once the save
       returns. Flat, this held the shimmer for a further four hundred milliseconds after the
       work was done, every time: a two-second save shimmered for 2.2 seconds, and the panel sat
       there saying it was working on something it had already finished. The floor is a minimum
       on how long the shimmer is SEEN, which is a subtraction, and `useSkeletonGate` next door
       has always done it that way — the sentence above promising the same two thresholds was
       true of the first one only. */
    const remaining = Math.max(0, 400 - (Date.now() - shownAt.current));
    const timer = window.setTimeout(() => setWaiting(false), remaining);
    return () => window.clearTimeout(timer);
  }, [pending, waiting]);

  return waiting;
}
