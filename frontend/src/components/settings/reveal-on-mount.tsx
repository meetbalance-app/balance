"use client";

import { useEffect, useRef } from "react";

/**
 * A FORM THAT OPENS OUT OF VIEW HAS NOT OPENED — the owner, 19 September 2026: "als je op
 * Toevoegen klikt … dan moet hij naar beneden scrollen naar dat formulier als deze buiten beeld
 * staat. Anders lijkt het net of er niks gebeurd." The add cards on Investments, Assets and Crypto
 * stand under the list (her answer 10: what you have before what you are adding), so on a long
 * list the head's button opens a card the reader cannot see.
 *
 * Dropped as the first child of the card that appears: on mount it looks at its parent, and only
 * when the parent is not wholly inside the viewport does it scroll it there — `nearest`, so a
 * card that is already visible does not move, and a card just below the fold comes up by the
 * little it needs rather than jumping to the top. Renders nothing. One line at each call site,
 * which is what keeps the guarded files' hunks to one line.
 */
export function RevealOnMount() {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const host = ref.current?.parentElement;
    if (!host || typeof host.scrollIntoView !== "function") return;
    const rect = host.getBoundingClientRect();
    const viewport = window.innerHeight || document.documentElement.clientHeight;
    const inView = rect.top >= 0 && rect.bottom <= viewport;
    if (!inView) host.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, []);
  return <span ref={ref} hidden data-reveal-on-mount />;
}
