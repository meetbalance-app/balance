"use client";

import { useCallback, useMemo, useRef } from "react";

/**
 * WHICH SURFACE IS THE READER LOOKING AT — a stack of the overlays that are open, topmost last.
 *
 * This exists because React context could not answer the question. `DialogPortalContainerContext`
 * was built for it and had exactly one provider (`DialogShell`) and one consumer — the undo bar,
 * which reads it INSIDE `UndoToastProvider`. That provider is mounted above every dialog in the
 * tree, and context only flows down, so the read returned the default `null` forever and the whole
 * in-dialog branch of the bar was unreachable code.
 *
 * A module-level stack is not a workaround for that; it is the shape the question actually has.
 * "The overlay the reader is looking at" is a property of the SCREEN, not of a position in one
 * component tree — and there are four independent shells (`DialogShell`, `SidePanel`, the mobile
 * `BottomSheet`, and two framer-motion drawers) that would each have had to grow a provider and
 * agree on it. They register here instead, in one line each.
 *
 * TWO QUESTIONS, ONE STACK, and they need different answers — which is what `kind` is for:
 *
 *  - "where does a CONFIRMATION belong": on the topmost PANEL. A popover is not a place to put an
 *    undo bar; it is small, it sits over a panel, and it closes the moment you reach for anything.
 *  - "who should react to ESCAPE": the topmost overlay of ANY kind. Every dismiss handler in this
 *    app was a bare `document` listener with no notion of depth, so a confirm dialog opened from
 *    inside a side panel closed BOTH on one press — and the date picker inside a dialog took the
 *    dialog down with it. Only the top of the stack acts; everything under it stays put.
 */

type SurfaceKind = "panel" | "popover";

interface Surface {
  element: HTMLElement;
  kind: SurfaceKind;
}

type Listener = () => void;

const stack: Surface[] = [];
const listeners = new Set<Listener>();
let topPanel: HTMLElement | null = null;

function recompute() {
  let next: HTMLElement | null = null;
  for (let i = stack.length - 1; i >= 0; i--) {
    if (stack[i]!.kind === "panel") {
      next = stack[i]!.element;
      break;
    }
  }
  // Identity, not equality: `useSyncExternalStore` re-renders on every changed snapshot, and
  // returning a fresh value for an unchanged top would loop.
  if (next === topPanel) return;
  topPanel = next;
  for (const listener of listeners) listener();
}

export function subscribeTopSurface(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The topmost PANEL — what a confirmation is placed against. */
export function getTopSurface(): HTMLElement | null {
  return topPanel;
}

/** The server has no screen, so there is no surface. Kept separate so SSR never reads the stack. */
export function getServerTopSurface(): null {
  return null;
}

/**
 * Put an element on the stack and take it off again. The imperative form, for callers that already
 * know when their overlay opens and closes — `useDismissable` uses it from an effect, where a ref's
 * `.current` is filled in by the time the effect runs.
 */
export function registerSurface(element: HTMLElement, kind: SurfaceKind): () => void {
  stack.push({ element, kind });
  recompute();
  let released = false;
  return () => {
    if (released) return;
    released = true;
    for (let i = stack.length - 1; i >= 0; i--) {
      if (stack[i]!.element === element) {
        stack.splice(i, 1);
        break;
      }
    }
    recompute();
  };
}

/** Is this element still on the stack at all — open, whether or not it is in front. */
export function isSurfaceOpen(element: HTMLElement | null): boolean {
  if (!element) return false;
  return stack.some((entry) => entry.element === element);
}

/** Is this element the overlay in front? Read it in a dismiss handler, never during render. */
export function isTopmostSurface(element: HTMLElement | null): boolean {
  if (!element || stack.length === 0) return false;
  return stack[stack.length - 1]!.element === element;
}

export interface OverlaySurface<T extends HTMLElement> {
  /** Attach to the panel element. Registers for as long as it is mounted. */
  ref: (element: T | null) => void;
  /**
   * Is this overlay the one in front? Read it inside a dismiss handler, never during render:
   * the answer changes without a re-render, on purpose (see below).
   */
  isTopmost: () => boolean;
}

/**
 * Register an overlay for as long as its element is mounted.
 *
 * A REF, deliberately, and not an effect over the element in state. Holding the panel in state
 * means the ref callback writes state on attach and on detach, and React calls it on both — so any
 * shell whose panel remounts writes state, re-renders, remounts, and writes again. That is not
 * hypothetical: `transaction-detail-drawer.test.tsx` mocks framer-motion with a Proxy that returns
 * a NEW component function on every property access, so `motion.aside` is a different type each
 * render and the subtree remounts every time. The state version turned that into "Maximum update
 * depth exceeded" — a real render loop the app's own shells could reach by other means.
 *
 * Registering straight from the ref keeps the whole mechanism out of React's render cycle: the
 * stack changes, the bar is told, and the shell itself never re-renders for it.
 */
export function useOverlaySurfaceRef<T extends HTMLElement>(
  kind: SurfaceKind = "panel",
): OverlaySurface<T> {
  // What this hook currently has on the stack, so a re-attach replaces rather than duplicates.
  const registered = useRef<HTMLElement | null>(null);

  const release = useRef<(() => void) | null>(null);

  const ref = useCallback(
    (element: T | null) => {
      if (registered.current === element) return;
      release.current?.();
      release.current = null;
      registered.current = element;
      if (element) release.current = registerSurface(element, kind);
    },
    [kind],
  );

  const isTopmost = useCallback(() => isTopmostSurface(registered.current), []);

  return useMemo(() => ({ ref, isTopmost }), [ref, isTopmost]);
}
