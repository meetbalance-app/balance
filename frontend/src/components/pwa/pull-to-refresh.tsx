"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { MOBILE_QUERY } from "@/hooks/use-is-mobile";

/** True while the phone shell's viewport lock is in force — `globals.css` pins `html`/`body`
 *  below 768px (overflow hidden, body fixed), the iOS workaround the reset below exists for.
 *
 *  ASKED AT EVENT TIME, NOT AT MOUNT: the same window can cross the breakpoint by a resize or a
 *  rotation, and a listener that remembered the answer would be wrong from then on. */
function documentIsPinned(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(MOBILE_QUERY).matches;
}

/**
 * Comprehensive iOS PWA scroll-position reset.
 * iOS Safari PWA keeps a "virtual" scroll offset on window, body and
 * documentElement after the keyboard or WebAuthn system UI shifts the
 * viewport. Resetting all three + triggering a WebKit reflow via a
 * micro height-change forces the engine to reanchor fixed elements.
 *
 * FOR A PINNED DOCUMENT ONLY, and the reset decides that itself so every caller is covered —
 * the two listeners below and the app-lock gate's unlock. It was written when `html` and
 * `body` were locked at every width, so `window.scrollTo(0, 0)` could move nothing a reader
 * could see. Her ground change of 11 September 2026 (#989) gave the desktop's scrolling back
 * to the document, and from that day every blur of an input — pressing Save, clicking the next
 * field, picking a category from the picker — threw the page to the top, on every screen with
 * a form. The tester's report of 20 September 2026: "ik druk op opslaan en zoef, de pagina
 * zoeft naar boven". Measured on the running build: a click beside a settings field went from
 * scrollY 495 to 0, and the rule prompt under a transaction row stood at y=767 in a 700px
 * window the instant after the category was chosen.
 *
 * The gate is the phone shell's own breakpoint, the one width at which the CSS lock still holds
 * and the iOS offset this undoes can still occur. NOT "is overflow hidden right now": the modal
 * scroll lock sets that on a desktop too, and a blur inside a dialog would have thrown the page
 * behind it to the top just the same.
 */
export function hardScrollReset(delay = 100): void {
  if (!documentIsPinned()) return;
  setTimeout(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" as ScrollBehavior });
    if (document.body) document.body.scrollTop = 0;
    if (document.documentElement) document.documentElement.scrollTop = 0;

    // Trigger WebKit reflow: briefly change body height to force recalculation.
    const orig = document.body.style.height;
    document.body.style.height = "100.1%";
    setTimeout(() => {
      document.body.style.height = orig;
      window.dispatchEvent(new Event("resize"));
    }, 50);
  }, delay);
}

// Minimum raw finger travel (px) before the pull indicator appears at all.
// Keeps accidental micro-swipes from triggering anything visible.
const DEADZONE = 24;
// px of raw pull (beyond deadzone) required to confirm a refresh.
const THRESHOLD = 100;

/** The nearest scrolling ancestor of a touch target, or null when there is none.
 *
 *  BELOW 768px THE DOCUMENT DOES NOT SCROLL. `html` and `body` are `overflow: hidden` there (a
 *  deliberate iOS `position: fixed` workaround in globals.css), so `window.scrollY` is
 *  permanently 0 and every guard written against it was inert. What actually scrolls is a
 *  container — the phone shell's `<main>`, a drawer, a sheet — and that is what has to be asked.
 *  (From 768px up the document has scrolled since 11 September 2026 — see `documentIsPinned`.) */
function scrollingAncestor(target: EventTarget | null): HTMLElement | null {
  let el = target as HTMLElement | null;
  while (el && el !== document.documentElement) {
    const overflow = window.getComputedStyle(el).overflowY;
    if (overflow === "auto" || overflow === "scroll") return el;
    el = el.parentElement;
  }
  return null;
}

/** True when the pull belongs to a scrolled container rather than to this handler. */
function targetIsScrollable(target: EventTarget | null): boolean {
  const scroller = scrollingAncestor(target);
  return scroller !== null && scroller.scrollTop > 0;
}

export function PullToRefresh() {
  const [pullY, setPullY] = useState(0);
  const [releasing, setReleasing] = useState(false);
  const startY = useRef<number | null>(null);
  const active = useRef(false);
  const qc = useQueryClient();

  useEffect(() => {
    // Activate in PWA standalone mode AND in regular browser (touch devices).
    // We suppress the native browser PTR via CSS (overscroll-behavior-y: none on
    // html/body in globals.css) and replace it with this controlled version that
    // has a proper deadzone and visual indicator.

    function onTouchStart(e: TouchEvent) {
      /* THE GESTURE BELONGS TO THE CONTENT, and it used to belong to the whole document. The
         guard here was `window.scrollY > 0`, which is permanently false in this app, so a
         downward drag STARTING ON THE HEADER OR THE TAB BAR armed the pull — 91px of travel from
         a place nobody is reading. Ask the real scroller instead: no scrolling ancestor means the
         finger is on chrome, and a scrolled one means the pull is that container's. */
      const scroller = scrollingAncestor(e.target);
      if (!scroller || scroller.scrollTop > 0) return;
      const touch = e.touches[0];
      if (!touch) return;
      startY.current = touch.clientY;
      active.current = true;
    }

    function onTouchMove(e: TouchEvent) {
      if (!active.current || startY.current === null) return;
      const touch = e.touches[0];
      if (!touch) return;
      const raw = touch.clientY - startY.current;
      if (raw <= 0) {
        setPullY(0);
        return;
      }
      // Ignore micro-movements inside the deadzone — nothing visible yet.
      const effective = Math.max(raw - DEADZONE, 0);
      if (effective === 0) {
        setPullY(0);
        return;
      }
      // Elastic resistance: sqrt damping capped well above threshold.
      const dampened = Math.min(Math.sqrt(effective * THRESHOLD * 1.5), THRESHOLD * 1.4);
      setPullY(dampened);
    }

    function onTouchEnd() {
      if (!active.current) return;
      active.current = false;
      if (pullY >= THRESHOLD) {
        setReleasing(true);
        /* A PULL MEANS "GET ME FRESH NUMBERS", and it used to mean "throw this session away".
           `window.location.reload()` discarded the filters, the search text and any open sheet,
           on a gesture a reader can make by accident. Invalidating every query refetches the same
           data the reload would have fetched, and leaves the screen they were on standing. */
        setTimeout(() => {
          void qc.invalidateQueries();
          setReleasing(false);
          setPullY(0);
        }, 300);
      } else {
        setReleasing(false);
        setPullY(0);
      }
      startY.current = null;
    }

    document.addEventListener("touchstart", onTouchStart, { passive: true });
    document.addEventListener("touchmove", onTouchMove, { passive: true });
    document.addEventListener("touchend", onTouchEnd);

    // Block iOS Safari native pull-to-refresh when at scroll top.
    // Must be non-passive so preventDefault() actually works.
    // Skip if the touch is inside a scrollable container (modal/drawer).
    function onTouchMoveBlockNative(e: TouchEvent) {
      if (e.touches.length > 1) {
        e.preventDefault();
        return;
      } // block pinch-zoom
      if (targetIsScrollable(e.target)) return; // let modal/drawer scroll freely
      /* The `window.scrollY === 0` term that used to stand here was vacuous, not load-bearing:
         below 768px the document never scrolls, so it was always true there — and `startY` is
         only ever set by a touch that began inside a scrolling container, so at desktop width
         `delta` is 0 and this branch is inert. The line above had already established that this
         pull is not a scrolled container's. Removing it changed nothing at runtime and stopped the
         file claiming to check something it cannot see. Native iOS pull-to-refresh stays
         suppressed exactly as before. */
      if (e.touches.length === 1) {
        // Non-null: guarded by e.touches.length === 1 above.
        const touch = e.touches[0]!;
        const delta = touch.clientY - (startY.current ?? touch.clientY);
        if (delta > DEADZONE / 2) e.preventDefault();
      }
    }
    document.addEventListener("touchmove", onTouchMoveBlockNative, { passive: false });

    // Global focusout reset: when any input loses focus on iOS, the keyboard
    // dismisses but the viewport stays at the shifted scroll offset. (Phone shell only —
    // `hardScrollReset` decides that itself.)
    function onFocusOut(e: FocusEvent) {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      const tag = target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) {
        hardScrollReset();
      }
    }
    document.addEventListener("focusout", onFocusOut);

    // Reset iOS viewport zoom whenever the PWA regains focus (e.g. after
    // switching from Google Authenticator back to Balance).
    function onVisibilityChange() {
      if (document.visibilityState !== "visible") return;
      hardScrollReset();
    }
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      document.removeEventListener("touchstart", onTouchStart);
      document.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("touchmove", onTouchMoveBlockNative);
      document.removeEventListener("touchend", onTouchEnd);
      document.removeEventListener("focusout", onFocusOut);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [pullY, qc]);

  if (pullY <= 2 && !releasing) return null;

  const progress = Math.min(pullY / THRESHOLD, 1);
  const triggered = pullY >= THRESHOLD || releasing;

  return (
    <div
      className="fixed top-0 left-0 right-0 z-[100] flex justify-center pointer-events-none"
      style={{ paddingTop: `${Math.min(pullY * 0.7, 56)}px` }}
    >
      <div
        className={`w-9 h-9 rounded-full bg-bg-surface border border-border shadow-soft flex items-center justify-center transition-colors ${triggered ? "scale-110" : ""}`}
        style={{ opacity: Math.min(progress * 1.5, 1) }}
      >
        <RefreshCw
          size={16}
          className={`text-accent ${triggered ? "animate-spin" : ""}`}
          style={{ transform: `rotate(${progress * 270}deg)` }}
        />
      </div>
    </div>
  );
}
