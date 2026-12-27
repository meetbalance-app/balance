"use client";

import { useEffect, useState } from "react";

// Below Tailwind's `md` (768px) — phones + small portrait tablets get the dedicated
// mobile app shell; md+ keeps the unchanged desktop layout. Exported because it is also the
// width at which `globals.css` pins the document (`html`/`body` overflow hidden, body fixed):
// code that must know whether the DOCUMENT scrolls asks this query, not a copy of the number.
export const MOBILE_QUERY = "(max-width: 767px)";

/** True when the viewport is mobile-width. Safe to read on first render here because the
 *  only consumer (AuthenticatedLayout) renders client-side after the async auth check, so
 *  `window` exists and there's no SSR/hydration mismatch. */
export function useIsMobile(): boolean {
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia(MOBILE_QUERY).matches : false,
  );

  useEffect(() => {
    const mq = window.matchMedia(MOBILE_QUERY);
    const onChange = () => setIsMobile(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return isMobile;
}
