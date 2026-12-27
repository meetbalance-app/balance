"use client";

/**
 * A FAILED REFRESH KEEPS WHAT IS SHOWN (#2087, the owner's decision of 6 October 2026).
 *
 * TanStack keeps `data` when a refetch fails and sets `isError` beside it. The card drew its error
 * state over figures it still held, and the reader had to press "Show the last figures" to get
 * them back. Now the figures stay, with `CardStale`'s line saying when they were last brought up to
 * date; the error state is for a card with nothing to show yet.
 *
 * WHY ONE FUNCTION AND NOT FOURTEEN COPIES. The rule is two lines, and two lines copied fourteen
 * times diverge fourteen ways. `hasFigures` is the card's own judgement: whether what it holds is
 * worth showing.
 */
export function useStaleFallback(isError: boolean, hasFigures: boolean) {
  return {
    /** The read failed and there is nothing to show yet: draw the error state. */
    errored: isError && !hasFigures,
    /** The refresh failed; the figures on screen are the last good ones, and the card says so. */
    showStale: isError && hasFigures,
  };
}
