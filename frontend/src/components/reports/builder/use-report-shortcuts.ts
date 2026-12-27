"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ReportTemplateConfig } from "@/lib/types";

/**
 * Her §25 — the whole shortcut set, and the one rule that governs all of it:
 * "geen enkele werkt terwijl de cursor in een invoerveld of in een toelichting staat".
 *
 * That rule is not politeness. `cmd-Z` in a title field must undo the typing, not the last block
 * that moved; `Delete` in the note must delete a character, not the block the note is in. A shortcut
 * layer that does not check where the cursor is turns every text field in the builder into a trap.
 */

/** Is the reader typing? Then no shortcut fires (§25, T2).
 *  @internal Test seam (#1560): the test covers each element kind without a key event. */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || typeof el.closest !== "function") return false;
  if (el.isContentEditable) return true;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

export interface ReportShortcutHandlers {
  onDelete?: () => void;
  onDuplicate?: () => void;
  onUndo?: () => void;
  onRedo?: () => void;
  onEscape?: () => void;
  onMoveUp?: () => void;
  onMoveDown?: () => void;
  onPreviousPage?: () => void;
  onNextPage?: () => void;
  onPrint?: () => void;
  onFindInLibrary?: () => void;
  onZoomFit?: () => void;
}

export function useReportShortcuts(handlers: ReportShortcutHandlers) {
  const ref = useRef(handlers);
  ref.current = handlers;

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const h = ref.current;
      /* ESCAPE IS THE ONE EXCEPTION and her spec makes it: it closes the menu, the panel and the
         dialog, which are exactly the places a cursor sits when you want out. */
      if (event.key === "Escape") {
        h.onEscape?.();
        return;
      }
      if (isTyping(event.target)) return;

      const meta = event.metaKey || event.ctrlKey;

      if (!meta && (event.key === "Delete" || event.key === "Backspace")) {
        event.preventDefault();
        h.onDelete?.();
        return;
      }
      if (!meta) return;

      switch (event.key.toLowerCase()) {
        case "d":
          event.preventDefault();
          h.onDuplicate?.();
          break;
        case "z":
          event.preventDefault();
          if (event.shiftKey) h.onRedo?.();
          else h.onUndo?.();
          break;
        case "p":
          /* OUR DIALOG, NOT THE BROWSER'S (§25). The browser's print sheet renders the screen, and
             the screen is not the document — it is the document at a zoom, in a shell, with chrome. */
          event.preventDefault();
          h.onPrint?.();
          break;
        case "f":
          event.preventDefault();
          h.onFindInLibrary?.();
          break;
        case "0":
          /* HER §28: `cmd-0` is back to *passend*. It lives here rather than in a second key
             listener beside the zoom state, because the rule that no shortcut fires while the
             cursor is in a field has to be written once — a second listener is a second place for
             that rule to be almost right. The canvas registers this hook for this one handler. */
          event.preventDefault();
          h.onZoomFit?.();
          break;
        case "arrowup":
          event.preventDefault();
          h.onMoveUp?.();
          break;
        case "arrowdown":
          event.preventDefault();
          h.onMoveDown?.();
          break;
        case "arrowleft":
          event.preventDefault();
          h.onPreviousPage?.();
          break;
        case "arrowright":
          event.preventDefault();
          h.onNextPage?.();
          break;
        default:
          break;
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}

/**
 * Undo and redo over the composition — her §6 and §25, and the reason deleting a block needs no
 * confirmation: "Verwijderen kent geen bevestigingsvraag, maar wel een weg terug."
 *
 * IT REMEMBERS CONFIGS, NOT ACTIONS. A composition has no inverse operations worth writing — a
 * move, a resize and a delete would each need one, and the third is the only one anybody wants
 * back. Whole snapshots are cheap here (a config is a few kilobytes of JSON) and cannot drift from
 * the thing they restore.
 */
export function useReportHistory<T = ReportTemplateConfig>(limit = 50) {
  const past = useRef<T[]>([]);
  const future = useRef<T[]>([]);
  const [depth, setDepth] = useState({ undo: 0, redo: 0 });

  const sync = useCallback(() => {
    setDepth({ undo: past.current.length, redo: future.current.length });
  }, []);

  /** Called just BEFORE a change lands, with the state as it stands. */
  const remember = useCallback(
    (config: T) => {
      past.current = [...past.current.slice(-(limit - 1)), config];
      future.current = [];
      sync();
    },
    [limit, sync],
  );

  const undo = useCallback(
    (current: T): T | null => {
      const previous = past.current.at(-1);
      if (!previous) return null;
      past.current = past.current.slice(0, -1);
      future.current = [...future.current, current];
      sync();
      return previous;
    },
    [sync],
  );

  const redo = useCallback(
    (current: T): T | null => {
      const next = future.current.at(-1);
      if (!next) return null;
      future.current = future.current.slice(0, -1);
      past.current = [...past.current, current];
      sync();
      return next;
    },
    [sync],
  );

  const forget = useCallback(() => {
    past.current = [];
    future.current = [];
    sync();
  }, [sync]);

  return { remember, undo, redo, forget, canUndo: depth.undo > 0, canRedo: depth.redo > 0 };
}
