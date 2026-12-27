"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";

/**
 * A thin bar at the top of the screen while a page change is under way (#2197).
 *
 * A click on an internal link left the old screen standing, with no sign of life, until the new one
 * had loaded: the step from the dashboard to Envelopes read as stiff. The bar starts on the click
 * (or on back/forward) and is gone once the new path is rendered. Under `prefers-reduced-motion` the
 * blanket in `globals.css` takes its transition away; the bar itself stays visible.
 */

/** Longest the bar stays up when no new path ever renders (a navigation the router dropped). */
const GIVE_UP_MS = 10_000;

/**
 * @internal Test seam (#2197): the test reads which clicks start the bar without drawing it.
 *
 * Whether a click on `anchor` starts a page change to another path of this app. Not for a new tab
 * or window (a modifier key, a middle click, `target`), a download, another origin, or a link to
 * the path already on screen, whose hash or query change renders no new path to stop the bar.
 */
export function startsPageChange(
  anchor: HTMLAnchorElement,
  event: Pick<MouseEvent, "button" | "metaKey" | "ctrlKey" | "shiftKey" | "altKey">,
  current: { origin: string; pathname: string },
): boolean {
  if (event.button !== 0) return false;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
  if (anchor.hasAttribute("download")) return false;
  const target = anchor.getAttribute("target");
  if (target && target !== "_self") return false;
  const href = anchor.getAttribute("href");
  if (!href) return false;
  let url: URL;
  try {
    url = new URL(href, `${current.origin}${current.pathname}`);
  } catch {
    return false;
  }
  return url.origin === current.origin && url.pathname !== current.pathname;
}

export function NavigationProgress() {
  const pathname = usePathname();
  const [active, setActive] = useState(false);
  const [shownPath, setShownPath] = useState(pathname);
  const shown = useRef(pathname);

  // The new path rendered: the change is done. Set during the render, as React asks of state that
  // follows a prop, rather than in an effect that would render the bar once more.
  if (shownPath !== pathname) {
    setShownPath(pathname);
    setActive(false);
  }

  useEffect(() => {
    shown.current = pathname;
  }, [pathname]);

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      const anchor = (event.target as Element | null)?.closest?.("a");
      if (anchor && startsPageChange(anchor, event, window.location)) setActive(true);
    };
    const onPopState = () => {
      if (window.location.pathname !== shown.current) setActive(true);
    };
    // Capture phase: Next's `<Link>` cancels the click to route it itself, so by the bubble phase
    // every internal link reads as prevented.
    document.addEventListener("click", onClick, true);
    window.addEventListener("popstate", onPopState);
    return () => {
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("popstate", onPopState);
    };
  }, []);

  useEffect(() => {
    if (!active) return;
    const timer = window.setTimeout(() => setActive(false), GIVE_UP_MS);
    return () => window.clearTimeout(timer);
  }, [active]);

  return (
    <div
      aria-hidden
      data-testid="navigation-progress"
      data-active={active ? "true" : "false"}
      className="pointer-events-none fixed inset-x-0 top-0 z-[100] h-[2px]"
    >
      <div
        className={
          active
            ? "h-full w-[80%] bg-accent opacity-100 transition-[width] duration-[var(--t-kamer)] ease-vorm"
            : "h-full w-0 bg-accent opacity-0"
        }
      />
    </div>
  );
}
