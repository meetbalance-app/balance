/**
 * useKeyboardShortcuts — X7
 *
 * Global keyboard shortcuts:
 *   /       — focus transaction search bar
 *   s       — trigger sync
 *   Esc     — close open modals (dispatches a 'kb:esc' event)
 *   ? / h   — show keyboard shortcuts overlay
 *   ← / →   — previous / next month (dispatches kb:prevMonth / kb:nextMonth)
 *   g + s   — navigate to settings
 *   n       — new manual transaction (dispatches kb:newTransaction)
 *   a       — toggle accounts panel (dispatches kb:toggleAccounts)
 *   ⌘K / ⌃K — open command palette (dispatches kb:openPalette)
 */

import { useEffect, useRef } from "react";

export interface KeyboardShortcutsOptions {
  onSync?: () => void;
  onShowOverlay?: () => void;
  onNavigateSettings?: () => void;
}

export function useKeyboardShortcuts({
  onSync,
  onShowOverlay,
  onNavigateSettings,
}: KeyboardShortcutsOptions = {}) {
  const pendingG = useRef(false);
  const pendingGTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    function handler(e: KeyboardEvent) {
      // Ignore when focus is in a form field or editable element
      const tag = (e.target as HTMLElement)?.tagName;
      const inInput =
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        (e.target as HTMLElement)?.isContentEditable;

      // Command palette: ⌘K (mac) / Ctrl+K. Works even inside inputs so it can be
      // opened from anywhere; the browser's "focus address bar" default is prevented.
      if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("kb:openPalette"));
        return;
      }

      if ((e.key === "?" || e.key === "h") && !inInput) {
        e.preventDefault();
        onShowOverlay?.();
        return;
      }

      if (e.key === "Escape") {
        window.dispatchEvent(new CustomEvent("kb:esc"));
        pendingG.current = false;
        return;
      }

      if (inInput) return;

      if (e.key === "/") {
        e.preventDefault();
        const el = document.querySelector<HTMLInputElement>("[data-search-input]");
        el?.focus();
        el?.select();
        return;
      }

      // Arrow key period navigation: skip when a modal/dialog is open or when
      // an interactive element (button, link, combobox, etc.) has focus, to
      // avoid conflicting with scroll, focus traversal, and screen readers.
      if (
        (e.key === "ArrowLeft" || e.key === "ArrowRight") &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        const focusedTag = (document.activeElement as HTMLElement)?.tagName;
        const focusedRole = (document.activeElement as HTMLElement)?.getAttribute("role");
        const dialogOpen = !!document.querySelector("[role='dialog'], [role='alertdialog']");
        const onInteractive =
          focusedTag === "BUTTON" ||
          focusedTag === "A" ||
          focusedRole === "button" ||
          focusedRole === "link" ||
          focusedRole === "listbox" ||
          focusedRole === "combobox" ||
          focusedRole === "option" ||
          focusedRole === "slider" ||
          focusedRole === "menuitem";
        if (dialogOpen || onInteractive) return;
        e.preventDefault();
        window.dispatchEvent(
          new CustomEvent(e.key === "ArrowLeft" ? "kb:prevMonth" : "kb:nextMonth"),
        );
        return;
      }

      if (e.key === "n" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("kb:newTransaction"));
        return;
      }

      if (e.key === "a" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("kb:toggleAccounts"));
        return;
      }

      // g → s two-key sequence for settings navigation
      if (e.key === "g" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        pendingG.current = true;
        if (pendingGTimer.current) clearTimeout(pendingGTimer.current);
        pendingGTimer.current = setTimeout(() => {
          pendingG.current = false;
        }, 1000);
        return;
      }

      if (e.key === "s" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (pendingG.current) {
          e.preventDefault();
          pendingG.current = false;
          if (pendingGTimer.current) clearTimeout(pendingGTimer.current);
          onNavigateSettings?.();
          return;
        }
        e.preventDefault();
        onSync?.();
        return;
      }

      // Reset pending-g on any other key
      if (pendingG.current) {
        pendingG.current = false;
        if (pendingGTimer.current) clearTimeout(pendingGTimer.current);
      }
    }

    window.addEventListener("keydown", handler);
    return () => {
      window.removeEventListener("keydown", handler);
      if (pendingGTimer.current) clearTimeout(pendingGTimer.current);
    };
  }, [onSync, onShowOverlay, onNavigateSettings]);
}
