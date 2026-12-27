"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { firstScreenSettled, subscribeFirstScreen } from "@/lib/first-screen";

/** Whether the first screen's figures have been answered (`lib/first-screen.ts`). */
export function useFirstScreenSettled(): boolean {
  return useSyncExternalStore(subscribeFirstScreen, firstScreenSettled, () => true);
}

/** A viewport's height below the fold: a card that close starts loading before it is scrolled to,
 *  so the reader scrolls onto figures, not skeletons (#2696, the owner's condition).
 *  @internal Exported for its test. */
export const NEAR_THE_FOLD = "0px 0px 100% 0px";

/** The board's cards that have come near in this document. */
const cameNear = new Set<string>();

/** @internal Test seam (#2696): a test that renders the board again starts with no card near. */
export function forgetCardsNear(): void {
  cameNear.clear();
}

/**
 * A CARD BELOW THE FOLD MOUNTS WHEN IT COMES NEAR (#2696, item 2): its reads wait until it is within
 * a viewport of the screen, and in any case until the first screen's figures are answered, so
 * they never queue in front of the figures on screen. Until then a placeholder of the card's height
 * holds its place, so the cards under it do not all count as near at once and the page does not
 * jump. Once mounted it stays mounted.
 */
export function DeferUntilNear({
  children,
  minHeight = 240,
  placeholderId,
  card,
}: {
  children: ReactNode;
  minHeight?: number;
  /** The id the card carries when mounted, so a link that scrolls to it finds its place. */
  placeholderId?: string;
  /** A card of the board: once it has come near it mounts at once wherever it is drawn again (the
   *  card in the hand while dragging, the card dropped into another column). */
  card?: string;
}) {
  const settled = useFirstScreenSettled();
  const ref = useRef<HTMLDivElement>(null);
  // Without an observer (an old browser) every card counts as near; the server draws placeholders.
  const [near, setNear] = useState(
    () =>
      typeof window !== "undefined" &&
      (typeof IntersectionObserver === "undefined" || (card !== undefined && cameNear.has(card))),
  );
  useEffect(() => {
    if (near && card !== undefined) cameNear.add(card);
  }, [near, card]);

  useEffect(() => {
    if (near) return;
    const el = ref.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setNear(true);
          observer.disconnect();
        }
      },
      { rootMargin: NEAR_THE_FOLD },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [near]);

  if (near && settled) return <>{children}</>;
  return (
    <div
      ref={ref}
      id={placeholderId}
      data-deferred-card=""
      aria-busy="true"
      style={{ minHeight }}
    />
  );
}
