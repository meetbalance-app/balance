import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useChartScrubber } from "./use-chart-scrubber";

describe("useChartScrubber", () => {
  it("starts with no active index", () => {
    const { result } = renderHook(() => useChartScrubber());
    expect(result.current.activeIndex).toBeNull();
  });

  it("tracks the active tooltip index on move", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: 3 }));
    expect(result.current.activeIndex).toBe(3);
  });

  it("resets on leave", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: 2 }));
    act(() => result.current.scrubberHandlers.onMouseLeave());
    expect(result.current.activeIndex).toBeNull();
  });

  it("ignores missing or negative indices", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: 1 }));
    act(() => result.current.scrubberHandlers.onMouseMove(undefined));
    expect(result.current.activeIndex).toBeNull();
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: 1 }));
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: -1 }));
    expect(result.current.activeIndex).toBeNull();
  });
});

/**
 * A FINGER MOVES IT TOO — the half recharts 3 broke, and the half nothing was watching.
 *
 * Until 3, a finger drag arrived at the chart's `onMouseMove`, so binding the mouse pair was
 * enough and this hook said so in its own docstring. recharts 3 routes touch through `onTouchMove`
 * instead, and none of the three things that guard this repository drives a finger: the type-check
 * sees two valid handlers, the unit suite called the mouse one, and Playwright uses a mouse. The
 * bump went green with the phone scrubber dead.
 *
 * So these two cases are the gate that was missing rather than a test of the fix.
 */
describe("a finger, not only a mouse", () => {
  it("moves the index on a touch drag", () => {
    const { result } = renderHook(() => useChartScrubber());

    act(() => result.current.scrubberHandlers.onTouchMove({ activeTooltipIndex: 4 }));

    expect(result.current.activeIndex).toBe(4);
  });

  it("lets go when the finger lifts", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onTouchMove({ activeTooltipIndex: 4 }));

    act(() => result.current.scrubberHandlers.onTouchEnd());

    expect(result.current.activeIndex).toBeNull();
  });

  it("reads a touch index the same way it reads a mouse one", () => {
    /* recharts 3 hands both handlers ONE `nextState` shape (its own
       `externalEventsMiddleware` builds it once, whatever the event), which is what makes a single
       reader correct for both. If that ever stops being true this is where it shows. */
    const { result } = renderHook(() => useChartScrubber());

    act(() => result.current.scrubberHandlers.onTouchMove({ activeTooltipIndex: -1 }));
    expect(result.current.activeIndex).toBeNull();

    act(() => result.current.scrubberHandlers.onTouchMove(undefined));
    expect(result.current.activeIndex).toBeNull();
  });
});

/* THE SHAPE THE LIBRARY ACTUALLY SENDS, which is what the first version of this suite never used.
 *
 * `recharts/es6/state/selectors/combiners/combineActiveTooltipIndex.js` returns `null` or
 * `String(clampedIndex)` — a STRING, on every success path, for mouse and finger alike. The tests
 * above fed the hook numbers because that is what the hook expected, so they agreed with the
 * hook's assumption and told us nothing about the library. These use the real shape, and every one
 * of them goes red against a reader that only accepts a number. */
describe("the value recharts 3 really sends", () => {
  it("takes a stringified index, which is all recharts ever sends", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: "3" }));
    expect(result.current.activeIndex).toBe(3);
  });

  it("takes a stringified zero — the first bucket is a real answer, not an absence", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: "0" }));
    expect(result.current.activeIndex).toBe(0);
  });

  it("takes it under a finger too, which is the half #891 was about", () => {
    const { result } = renderHook(() => useChartScrubber());
    act(() => result.current.scrubberHandlers.onTouchMove({ activeTooltipIndex: "5" }));
    expect(result.current.activeIndex).toBe(5);
    act(() => result.current.scrubberHandlers.onTouchEnd());
    expect(result.current.activeIndex).toBeNull();
  });

  it("refuses a non-index string rather than reading it as zero", () => {
    const { result } = renderHook(() => useChartScrubber());
    // Sankey and Treemap send a path like `children[2]`; `Number("")` and `Number(null)` are both
    // 0, so an empty value must not become the first bucket.
    for (const bad of ["children[2]", "", "  ", "1.5", "-1"]) {
      act(() => result.current.scrubberHandlers.onMouseMove({ activeTooltipIndex: bad }));
      expect(result.current.activeIndex).toBeNull();
    }
  });
});
