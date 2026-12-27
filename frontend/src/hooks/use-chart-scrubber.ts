"use client";

import { useCallback, useState } from "react";

/**
 * Minimal shape of the state Recharts passes to its mouse/touch callbacks.
 *
 * `activeTooltipIndex` IS A STRING, ALWAYS — and the sentence that used to stand here said the
 * guard "already handled every one of them", which was exactly backwards. Read the library rather
 * than its types: `state/selectors/combiners/combineActiveTooltipIndex.js` returns `null` or
 * `String(clampedIndex)`, on every success path, since recharts 3. A guard of
 * `typeof idx === "number"` therefore matched NOTHING, and the scrubber was dead under a mouse as
 * well as under a finger — #891 bound the touch handlers correctly and changed nothing anyone
 * could see, because the reader below them rejected every value that arrived.
 *
 * The tests missed it for the reason worth remembering: they fed the hook numbers, which is what
 * the hook expected, so they measured the assumption instead of the library. The suite now sends
 * what recharts sends.
 */
type ScrubState = { activeTooltipIndex?: number | string | null } | null | undefined;

/**
 * Tracks the data index the user is hovering/scrubbing on a Recharts categorical chart, so an
 * Apple-Stocks-style scrubber works under a finger while the ordinary hover tooltip works under a
 * mouse.
 *
 * RECHARTS 3 SPLIT TOUCH FROM MOUSE, and this hook's whole premise was the opposite. It used to
 * say — correctly, for recharts 2 — that "Recharts routes finger drags through the same
 * `onMouseMove` callback as the mouse". In 3 a finger drag goes to `onTouchMove` instead
 * (`chart/RechartsWrapper.js`: `myOnTouchMove` dispatches `touchEventAction` and then the external
 * handler under the key `onTouchMove`), and `onMouseMove` is never called for it. Binding only the
 * mouse pair therefore leaves the phone scrubber dead — silently, because a type-check, a unit
 * suite and a Playwright pass all drive a mouse.
 *
 * THE TOUCH HANDLER GETS THE SAME STATE, which is what makes the repair this small: read from the
 * library's own `externalEventsMiddleware`, every external handler is invoked with one `nextState`
 * carrying `activeTooltipIndex`, whatever event produced it. So one reader serves both, and
 * `onTouchEnd` clears exactly as `onMouseLeave` does.
 *
 * Spread `scrubberHandlers` onto the chart element and read `activeIndex` to drive a fixed header
 * readout. `activeIndex` is null when not scrubbing.
 */
export function useChartScrubber() {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  const onMove = useCallback((state: ScrubState) => {
    const raw = state?.activeTooltipIndex;
    // A number is accepted too — recharts 2 sent one, and the chart-synchronisation path in 3
    // still constructs one (`useChartSynchronisation.js`). `Number("")` is 0 and `Number(null)`
    // is 0, so an empty or absent value must be rejected BEFORE the conversion, not after it.
    const idx = typeof raw === "string" ? (raw.trim() === "" ? NaN : Number(raw)) : raw;
    setActiveIndex(typeof idx === "number" && Number.isInteger(idx) && idx >= 0 ? idx : null);
  }, []);

  const onLeave = useCallback(() => setActiveIndex(null), []);

  return {
    activeIndex,
    scrubberHandlers: {
      onMouseMove: onMove,
      onMouseLeave: onLeave,
      onTouchMove: onMove,
      onTouchEnd: onLeave,
    },
  };
}
