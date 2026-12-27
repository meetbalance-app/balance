"use client";

import { useEffect, useRef } from "react";
import { isTopmostSurface, registerSurface } from "@/components/ui/overlay-surface";

/**
 * ONE way to close a floating thing.
 *
 * There were about seventeen. Every popover in this app grew its own `document.addEventListener`
 * for dismissal, and because each was written on its own they disagreed on all three of the things
 * that matter: WHEN (mousedown in some, click in others, pointerdown in two), WHETHER Escape counts
 * (five had no key handler at all — the date picker announces itself as `role="dialog"` and could
 * only be dismissed with the mouse), and WHAT is "inside" (one root element, or a trigger plus a
 * portalled menu).
 *
 * The third one is why this takes refs rather than a single container: several of these popovers
 * portal their content to `document.body`, so "inside" is genuinely two elements that are not
 * related in the DOM, and a hook that assumed one container would silently break them.
 *
 * WHY POINTERDOWN. A `click` is dispatched on the nearest common ancestor of press and release, so
 * a drag that starts inside the popover and ends outside it dispatches OUTSIDE — the popover closes
 * under the reader's own selection. `mousedown` fixes that and ignores touch. `pointerdown` is the
 * one event that is both press-time and input-agnostic.
 *
 * WHY IT REGISTERS. Dismiss handlers listen on `document`, which has no idea what is in front of
 * what. A date picker inside a dialog took the dialog down with it on one Escape. Registering as a
 * `popover` puts it on the overlay stack, and only the top of that stack answers.
 */
export interface DismissableOptions {
  /** Is the floating thing on screen? Nothing is bound while it is not. */
  open: boolean;
  onClose: () => void;
  /**
   * Everything that counts as INSIDE — the content, and usually the trigger too, so the press that
   * begins a click on the trigger does not close what the click is about to toggle.
   *
   * The first ref with an element is the one registered on the overlay stack.
   */
  inside: Array<{ current: HTMLElement | null }>;
  /** Default true. `false` for a surface holding a form or a selection (category B). */
  outside?: boolean;
  /** Default true, and there is no good reason to pass false — see the shells. */
  escape?: boolean;
}

export function useDismissable({
  open,
  onClose,
  inside,
  outside = true,
  escape = true,
}: DismissableOptions): void {
  /* The caller writes `inside: [triggerRef, menuRef]`, a fresh array every render. Putting that in
     the dependency list would rebind both listeners on every keystroke; reading it from a ref keeps
     the handlers stable and still always current. Same for `onClose`. */
  const latest = useRef({ inside, onClose });
  latest.current = { inside, onClose };

  useEffect(() => {
    if (!open) return;

    const element = latest.current.inside.map((ref) => ref.current).find(Boolean) ?? null;
    const release = element ? registerSurface(element, "popover") : null;

    const isInside = (target: Node | null) =>
      target != null &&
      latest.current.inside.some((ref) => ref.current && ref.current.contains(target));

    // Only the thing in front answers — for the mouse exactly as for the key. `inside` is a list of
    // DOM containers, so a surface that PORTALS a popover of its own (the period picker holds a
    // date picker; both land in `document.body`) sees the child as a sibling, answers "outside" to
    // a press in it, and closes — taking the child with it before the click can land. Depth is the
    // fact `contains()` cannot have, and the stack has held it all along; it was only ever read on
    // Escape.
    const isBehindAnotherSurface = () => element != null && !isTopmostSurface(element);

    const onPointerDown = (event: PointerEvent) => {
      if (isInside(event.target as Node)) return;
      if (isBehindAnotherSurface()) return;
      latest.current.onClose();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (isBehindAnotherSurface()) return;
      latest.current.onClose();
    };

    if (outside) document.addEventListener("pointerdown", onPointerDown);
    if (escape) document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
      release?.();
    };
  }, [open, outside, escape]);
}
