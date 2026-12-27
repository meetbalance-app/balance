"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { Check, Undo2 } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";
import {
  getServerTopSurface,
  getTopSurface,
  isSurfaceOpen,
  subscribeTopSurface,
} from "@/components/ui/overlay-surface";

export interface UndoToastOptions {
  /** What HAPPENED, with the number in it: "20 transactions moved to Housing". Never "Done!". */
  message: string;
  /** Roll it back. Omit for an action that has nothing to undo — then the bar is a receipt. */
  onUndo?: () => void;
  /** Label for the action button; defaults to "Undo". */
  undoLabel?: string;
  /**
   * Identifies the KIND of action, so two of the same merge instead of replacing each other.
   *
   * Her v4.11 addition, and the reason it is not optional polish: with one bar at a time and no
   * merging, deleting two things in a row throws away the first Undo — the second bar replaces
   * it — and the bar becomes a promise it does not keep. Two of the same `mergeKey` become one
   * bar with a count and ONE Undo that rolls back the whole group.
   *
   * Omit it and the old behaviour stands: the new bar replaces the old, and that replacement is
   * itself the confirmation of the first action.
   */
  mergeKey?: string;
  /** Given the merged count, the sentence. Required to merge; without it there is nothing to say. */
  mergedMessage?: (count: number) => string;
  /**
   * WHAT THIS ONE BAR IS WORTH when it merges. Default 1, which is every caller that raises one
   * bar per thing.
   *
   * It exists because the provider counts BARS and her R14 asks for the number of THINGS: deleting
   * three blocks at once and then one more would have merged to "2 blokken verwijderd" with four
   * blocks gone — a false number in the slot that says what happened.
   */
  mergeCount?: number;
  /**
   * WHERE THE BAR STANDS when no surface is open. Default "corner", which is her dashboard rule:
   * bottom-left, because the ORB owns bottom-right.
   *
   * "center" is the report builder, added by her ruling of 4 September: "in de bouwer is er geen
   * ORB en staat het vel in het midden, en de pil hoort onder wat hij terugdraait" — so the bar
   * sits under the sheet, centred, at 26px. Opt-in rather than a rule about surfaces, because the
   * two builder screens WITHOUT a sheet (the archive, the subscriptions) are hers to place and she
   * has not placed them yet.
   */
  place?: "corner" | "center";
}

type ShowToast = (options: UndoToastOptions) => void;

const UndoToastContext = createContext<ShowToast>(() => {});

/**
 * Show an undo bar — R14.
 *
 * The rule is "do it, and let it be taken back", and its own sequencing clause is the important
 * half: the undo is built BEFORE the confirmation is removed, per action. Without that, deleting
 * twelve confirmations that guard eleven irreversible deletes is an instruction to lose data.
 *
 * So this is the prerequisite, not the point: a place for an undo to live. Nothing is removed by
 * introducing it.
 */
export function useUndoToast(): ShowToast {
  return useContext(UndoToastContext);
}

/**
 * EIGHT SECONDS — her rank-1 `tokens.css` (`toast 8000ms`) and R14, and her ruling of 3 September
 * (`ANTWOORD-eigen-pakket-3-september.md` §C6: "8 seconden, ook voor de ongedaan-pil van de
 * bouwer") over the ten that `SPEC/kaartmenu.md` had given the card-hide strip. Long enough that
 * hiding a card from a menu needs no confirmation dialog; one number for every bar in the app.
 *
 * Mirrored as `--dwell-strook` in `globals.css` so the value is findable from the stylesheet
 * side too; a dwell is not a transition, so it is deliberately not one of the five rungs.
 */
export const DURATION_MS = 8000;

export function UndoToastProvider({ children }: { children: React.ReactNode }) {
  const t = useT();
  const [toast, setToast] = useState<
    | (UndoToastOptions & {
        id: number;
        count: number;
        undos?: Array<() => void>;
        /** The panel that was open when the bar was raised — the thing the action was done TO. */
        raisedOn: HTMLElement | null;
      })
    | null
  >(null);
  const [paused, setPaused] = useState(false);
  const topSurface = useSyncExternalStore(subscribeTopSurface, getTopSurface, getServerTopSurface);
  /**
   * THE BAR BELONGS TO THE SURFACE IT WAS RAISED ON, NOT TO WHICHEVER ONE OPENS NEXT.
   *
   * Measured on 3 September 2026: a report was saved as new (a bar with a "show me" action, ten
   * seconds), and the delete-report item was chosen while it still stood. The bar followed the
   * TOP surface and landed on the confirmation dialog — over its Cancel and Delete buttons, so
   * neither could be pressed. Her rule places a bar "in een dialoog onderin" because a
   * confirmation is the answer to what was done in that dialog; a bar from an earlier action has
   * no business on a dialog that opened after it. So the placement is decided once, when the bar
   * is raised, and holds for as long as that surface is open; if the surface closes first, the
   * bar takes the corner.
   */
  const surface = toast?.raisedOn && isSurfaceOpen(toast.raisedOn) ? toast.raisedOn : null;
  // `topSurface` is read only so this component re-renders when the stack changes.
  void topSurface;
  /**
   * Where the bar sits when a surface is open, measured from that surface rather than positioned
   * inside it.
   *
   * Her rule is "in a dialog: at the bottom of THAT dialog", and the obvious reading —
   * `position:absolute` inside the panel — does not survive contact with the panels this app has.
   * `DialogShell`'s panel is `overflow-y-auto`, so an absolutely positioned child is placed against
   * the SCROLLABLE content box: it would sit at the bottom of everything the dialog contains and
   * scroll away with it, not at the bottom of what you can see. The mobile `BottomSheet` scrolls
   * too. Portalling in and using `sticky` would need each shell restructured around a non-scrolling
   * wrapper.
   *
   * Measuring gives her placement on all four shells without touching how any of them are built,
   * and it keeps the bar a direct child of `<body>` at `--z-toast`, which is what keeps it out from
   * under the blurred scrim. The surface is carried in the value so a stale rectangle from the
   * previous panel is never used for the next one.
   */
  const [placement, setPlacement] = useState<{
    surface: HTMLElement;
    left: number;
    bottom: number;
  } | null>(null);
  // Remaining time survives a pause, so hovering does not restart the eight seconds.
  const remaining = useRef(DURATION_MS);
  const startedAt = useRef(0);
  const seq = useRef(0);

  const show = useCallback<ShowToast>((options) => {
    // "Never more than one at a time" — a new one REPLACES the old, it does not stack. Two undo
    // bars is two offers and no way to tell which is which.
    seq.current += 1;
    remaining.current = DURATION_MS;
    setPaused(false);
    const raisedOn = getTopSurface();
    setToast((prev) => {
      // SAME action again: merge rather than replace, so the first Undo is not thrown away.
      const merges =
        prev &&
        options.mergeKey != null &&
        prev.mergeKey === options.mergeKey &&
        options.mergedMessage;
      if (!merges) return { ...options, id: seq.current, count: options.mergeCount ?? 1, raisedOn };
      // THE COUNT IS THINGS, NOT BARS — see `mergeCount`. A caller that raises one bar per thing
      // never passes it, and for them this is the increment it always was.
      const count = prev.count + (options.mergeCount ?? 1);
      const undos = [...(prev.undos ?? [prev.onUndo]), options.onUndo].filter(Boolean) as Array<
        () => void
      >;
      return {
        ...options,
        id: seq.current,
        count,
        raisedOn: prev.raisedOn,
        message: options.mergedMessage!(count),
        // One button, the whole group, NEWEST FIRST — undoing in the order the actions happened
        // would replay them against a tree that has already moved on.
        onUndo: undos.length ? () => [...undos].reverse().forEach((fn) => fn()) : undefined,
        undos,
      };
    });
  }, []);

  const dismiss = useCallback(() => setToast(null), []);

  useEffect(() => {
    if (!toast || paused) return;
    startedAt.current = Date.now();
    const timer = window.setTimeout(dismiss, remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - startedAt.current));
    };
  }, [toast, paused, dismiss]);

  useEffect(() => {
    if (!toast || !surface) {
      setPlacement(null);
      return;
    }
    const measure = () => {
      const rect = surface.getBoundingClientRect();
      setPlacement({
        surface,
        left: rect.left + rect.width / 2,
        // 16 above the panel's bottom edge, and never below the window's own margin — a panel that
        // runs off the bottom of the screen would otherwise push the bar off with it.
        bottom: Math.max(16, window.innerHeight - rect.bottom + 16),
      });
    };
    measure();
    // Feature-detected: jsdom has no ResizeObserver, and constructing it unguarded throws during
    // render — the same trap the accounts rail hit. The resize listener alone still covers a real
    // screen; the observer is what catches a panel that grows as its content loads.
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    observer?.observe(surface);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [toast, surface]);

  useEffect(() => {
    if (!toast) return;
    // Escape dismisses WITHOUT undoing: it closes the offer, it does not take it. Undo is a
    // deliberate act and a stray Escape is not one.
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") dismiss();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [toast, dismiss]);

  return (
    <UndoToastContext.Provider value={show}>
      {children}
      {(() => {
        if (!toast) return null;
        /**
         * ON the open surface when there is one, bottom-left of the window when there is not.
         *
         * Her rule, and the reason it is not a preference: a confirmation is the answer to what
         * you just did, so it belongs on the thing you did it to. Six of the nine callers raise
         * this bar from inside an open panel; putting it bottom-left of the window behind them is
         * the safe placement, not the right one.
         *
         * A surface that is open but not yet measured renders NOTHING for that frame. The
         * alternative is one frame bottom-left followed by a jump, and a confirmation that moves
         * reads as a second event.
         */
        const onSurface = surface !== null;
        if (onSurface && placement?.surface !== surface) return null;
        const node = (
          <div
            role="status"
            aria-live="polite"
            onMouseEnter={() => setPaused(true)}
            onMouseLeave={() => setPaused(false)}
            onFocus={() => setPaused(true)}
            onBlur={() => setPaused(false)}
            // Bottom LEFT: the ORB owns bottom-right, and a bar that lands under it is a bar
            // nobody can press. On a panel the orb is not in play, so it centres instead — and in
            // the report builder it centres for her own reason: the sheet is in the middle and the
            // bar belongs under what it takes back (`place`).
            className={
              onSurface
                ? "fixed z-[var(--z-toast)] flex -translate-x-1/2 items-center gap-3 rounded-pill bg-[color:rgb(var(--pill-bg))] px-[13px] py-[11px] text-[color:rgb(var(--pill-ink))] shadow-overlay"
                : toast.place === "center"
                  ? "fixed bottom-[26px] left-1/2 z-[var(--z-toast)] flex -translate-x-1/2 items-center gap-3 rounded-pill bg-[color:rgb(var(--pill-bg))] px-[13px] py-[11px] text-[color:rgb(var(--pill-ink))] shadow-overlay"
                  : "fixed bottom-6 left-6 z-[var(--z-toast)] flex items-center gap-3 rounded-pill bg-[color:rgb(var(--pill-bg))] px-[13px] py-[11px] text-[color:rgb(var(--pill-ink))] shadow-overlay"
            }
            style={
              onSurface && placement
                ? { left: placement.left, bottom: placement.bottom }
                : undefined
            }
          >
            <Check size={13} strokeWidth={stroke16(2)} className="flex-none" aria-hidden />
            <span className="text-[13px] leading-none">{toast.message}</span>
            {toast.onUndo && (
              <button
                type="button"
                onClick={() => {
                  toast.onUndo?.();
                  dismiss();
                }}
                className="flex-none inline-flex items-center gap-1.5 rounded-pill px-2 py-1 text-[13px] font-semibold underline underline-offset-2 transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-on-accent/60"
              >
                <Undo2 size={12} strokeWidth={stroke16(1.8)} aria-hidden />
                {toast.undoLabel ?? t("common.undo")}
              </button>
            )}
          </div>
        );
        // No portal. The bar stays a direct child of `<body>`, which is what keeps it out of every
        // panel's overflow and every scrim's stacking context; only its COORDINATES follow the
        // surface.
        return node;
      })()}
    </UndoToastContext.Provider>
  );
}
