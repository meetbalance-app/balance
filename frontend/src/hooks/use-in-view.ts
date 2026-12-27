"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Returns a ref + a boolean that flips to true the first time the element scrolls
 * into view (and stays true). Used to defer chart rendering so their built-in
 * draw/fill animations play exactly when they appear, not silently off-screen.
 */
export function useInViewOnce<T extends Element>(
  options: IntersectionObserverInit = { threshold: 0.2, rootMargin: "0px 0px -10% 0px" },
) {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);

  useEffect(() => {
    if (inView) return;
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      setInView(true);
      return;
    }
    const obs = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        setInView(true);
        obs.disconnect();
      }
    }, options);
    obs.observe(el);
    return () => obs.disconnect();
  }, [inView, options]);

  return { ref, inView };
}
