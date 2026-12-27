import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useSkeletonGate } from "./use-skeleton-gate";

/**
 * The two thresholds, on BOTH branches — her point 3 of 13 August.
 *
 * The hook's own note argues for them and they were implemented for the skeleton only: `dimmed`
 * was `isLoading && hasData`, with no threshold and no floor, so a 50ms refresh faded the card
 * and brought it back inside a blink. That is the flash the 200ms threshold exists to prevent,
 * on the branch beside it, and it is MORE visible than the skeleton's — the figures stay on
 * screen and change opacity under the reader's eye.
 *
 * These run on fake timers because the whole subject is when things happen, not whether.
 */
describe("useSkeletonGate", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  describe("the refresh dim", () => {
    it("does not dim at all when the refresh returns inside 200ms", () => {
      const { result, rerender } = renderHook(({ loading }) => useSkeletonGate(loading, true), {
        initialProps: { loading: true },
      });
      act(() => void vi.advanceTimersByTime(50));
      expect(result.current.dimmed).toBe(false);
      rerender({ loading: false });
      act(() => void vi.advanceTimersByTime(1000));
      expect(result.current.dimmed).toBe(false);
    });

    it("dims once the refresh passes 200ms", () => {
      const { result } = renderHook(() => useSkeletonGate(true, true));
      act(() => void vi.advanceTimersByTime(199));
      expect(result.current.dimmed).toBe(false);
      act(() => void vi.advanceTimersByTime(2));
      expect(result.current.dimmed).toBe(true);
    });

    it("holds the dim 400ms from when it APPEARED, not from when the refresh ended", () => {
      const { result, rerender } = renderHook(({ loading }) => useSkeletonGate(loading, true), {
        initialProps: { loading: true },
      });
      act(() => void vi.advanceTimersByTime(250)); // dim appeared at 200
      expect(result.current.dimmed).toBe(true);
      rerender({ loading: false }); // refresh ends at 250 — 50ms of dim so far
      act(() => void vi.advanceTimersByTime(349)); // 399ms since it appeared
      expect(result.current.dimmed).toBe(true);
      act(() => void vi.advanceTimersByTime(2)); // 401ms
      expect(result.current.dimmed).toBe(false);
    });

    it("never dims a card that has no figures — that is the skeleton's case", () => {
      const { result } = renderHook(() => useSkeletonGate(true, false));
      act(() => void vi.advanceTimersByTime(1000));
      expect(result.current.dimmed).toBe(false);
      expect(result.current.skeleton).toBe(true);
    });
  });

  describe("the first-fill skeleton", () => {
    it("does not appear when the load returns inside 200ms", () => {
      const { result, rerender } = renderHook(({ loading, has }) => useSkeletonGate(loading, has), {
        initialProps: { loading: true, has: false },
      });
      act(() => void vi.advanceTimersByTime(150));
      rerender({ loading: false, has: true });
      act(() => void vi.advanceTimersByTime(1000));
      expect(result.current.skeleton).toBe(false);
    });

    it("stays 400ms from when it appeared — the floor the extra `!hasData` term removed", () => {
      const { result, rerender } = renderHook(({ loading, has }) => useSkeletonGate(loading, has), {
        initialProps: { loading: true, has: false },
      });
      act(() => void vi.advanceTimersByTime(250)); // skeleton appeared at 200
      expect(result.current.skeleton).toBe(true);
      rerender({ loading: false, has: true }); // data lands at 250
      act(() => void vi.advanceTimersByTime(349));
      expect(result.current.skeleton).toBe(true);
      act(() => void vi.advanceTimersByTime(2));
      expect(result.current.skeleton).toBe(false);
    });

    it("is held 400ms and not 600 — the second timer that re-stamped the clock is gone", () => {
      const { result, rerender } = renderHook(({ loading, has }) => useSkeletonGate(loading, has), {
        initialProps: { loading: true, has: false },
      });
      act(() => void vi.advanceTimersByTime(200));
      rerender({ loading: false, has: true });
      act(() => void vi.advanceTimersByTime(401));
      expect(result.current.skeleton).toBe(false);
    });
  });
});
