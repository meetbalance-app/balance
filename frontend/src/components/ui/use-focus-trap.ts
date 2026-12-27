"use client";

import { useEffect } from "react";

/**
 * KEEP THE FOCUS INSIDE THE THING THAT SAYS IT IS MODAL.
 *
 * `aria-modal="true"` is a promise to assistive technology: everything outside this element is
 * unavailable until it closes. `SidePanel` made that promise and kept none of it — no trap, no
 * initial focus, no restore — and `BottomSheet` was not even a dialog, just a stacked div. Five
 * panels ran on the first, one of them the change-password panel. A promise in an attribute that
 * the behaviour does not keep is worse than no attribute at all, because a screen-reader user acts
 * on it.
 *
 * `DialogShell` had all of this and kept it to itself. This is that code, lifted out unchanged in
 * behaviour, so the three shells cannot drift apart again.
 *
 * ONLY THE TOPMOST TRAPS. Two traps on `document` fight each other for the focus: a confirmation
 * opened from inside a panel would have the panel underneath yanking focus back on every Tab. The
 * overlay stack answers which one is in front, and the others stand down while it is.
 */

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "textarea:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

function getFocusable(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (node) =>
      !node.hasAttribute("disabled") &&
      node.getAttribute("aria-hidden") !== "true" &&
      node.getAttribute("tabindex") !== "-1",
  );
}

export interface FocusTrapOptions {
  /** The panel. Read inside effects, so a plain ref is enough — no element state, no re-render. */
  ref: { current: HTMLElement | null };
  /** Is the surface on screen? */
  active: boolean;
  /** From `useOverlaySurfaceRef`. A trap that is not in front does nothing. */
  isTopmost: () => boolean;
}

export function useFocusTrap({ ref, active, isTopmost }: FocusTrapOptions): void {
  // Initial focus, and giving it back on the way out.
  useEffect(() => {
    if (!active) return;
    const panel = ref.current;
    if (!panel) return;

    const previouslyFocused =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;

    /* The panel itself is the fallback, which is why every shell using this needs `tabIndex={-1}`
       on it: a panel whose first render has no focusable child (a loading state, say) would
       otherwise leave the focus outside the thing that just claimed the screen. */
    const focusable = getFocusable(panel);
    (focusable[0] ?? panel).focus();

    return () => {
      /* Back where it came from — but only if that element is still in the document. A row that
         opened a panel and was then removed by the panel's own save would otherwise throw the
         focus to `<body>`, which reads as "the page started over". */
      if (previouslyFocused && document.contains(previouslyFocused)) {
        previouslyFocused.focus();
      }
    };
  }, [active, ref]);

  // Tab cycles within the panel instead of walking out of it.
  useEffect(() => {
    if (!active) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const panel = ref.current;
      if (!panel || !isTopmost()) return;

      const focusable = getFocusable(panel);
      if (focusable.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }

      // `length === 0` is guarded above, so both ends exist.
      const first = focusable[0]!;
      const last = focusable[focusable.length - 1]!;
      const activeElement = document.activeElement;

      if (event.shiftKey) {
        // `!contains` as well as `=== first`: focus can sit outside the panel entirely — on the
        // body after a click on the scrim — and shift-Tab from there belongs at the end.
        if (activeElement === first || !panel.contains(activeElement)) {
          event.preventDefault();
          last.focus();
        }
        return;
      }

      if (activeElement === last || !panel.contains(activeElement)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [active, ref, isTopmost]);
}
