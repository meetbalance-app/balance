"use client";

import { useEffect, useState } from "react";

/**
 * A plot's rendered height in CSS pixels, with the ref that measures it; null until measured.
 *
 * Her spacing rules are written in pixels (end labels 20px apart, 15px per slope label, a band of
 * at least 6px) while each chart is drawn in a viewBox that scales with the column, so a rule kept
 * in viewBox units drifts with the width: 20 units is 20.8px at 1440 and 19.2px at 1100. The
 * height turns her pixel into the unit the geometry works in. A callback ref, so a plot that
 * mounts after its component did is measured too.
 */
export function useRenderedHeight(): [(node: HTMLElement | null) => void, number | null] {
  const [node, setNode] = useState<HTMLElement | null>(null);
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    // Feature-detected: jsdom has no ResizeObserver, and the charts keep viewBox units there.
    if (!node || typeof ResizeObserver !== "function") return;
    const observer = new ResizeObserver((entries) => {
      const measured = entries[0]?.contentRect.height;
      if (measured) setHeight(measured);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, height];
}
