"use client";

import { useEffect } from "react";
import { Keyboard, X } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { DialogShell, DialogHead, DialogBody } from "@/components/ui/dialog-shell";

interface KeyboardShortcutsOverlayProps {
  open: boolean;
  onClose: () => void;
}

const SHORTCUTS = [
  { key: "⌘K", i18nKey: "keyboardShortcuts.commandPalette" },
  { key: "/", i18nKey: "keyboardShortcuts.focusSearch" },
  { key: "s", i18nKey: "keyboardShortcuts.sync" },
  { key: "Esc", i18nKey: "keyboardShortcuts.closeModal" },
  { key: "? / h", i18nKey: "keyboardShortcuts.showOverlay" },
  { key: "← / →", i18nKey: "keyboardShortcuts.prevNextMonth" },
  { key: "n", i18nKey: "keyboardShortcuts.newTransaction" },
  { key: "a", i18nKey: "keyboardShortcuts.toggleAccounts" },
  { key: "g s", i18nKey: "keyboardShortcuts.goSettings" },
] as const;

export function KeyboardShortcutsOverlay({ open, onClose }: KeyboardShortcutsOverlayProps) {
  const t = useT();

  // Also close on kb:esc
  useEffect(() => {
    if (!open) return;
    const handler = () => onClose();
    window.addEventListener("kb:esc", handler);
    return () => window.removeEventListener("kb:esc", handler);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <DialogShell onClose={onClose} ariaLabel={t("keyboardShortcuts.title")} size="confirm">
      <DialogHead className="flex items-center justify-between">
        <div className="flex items-center gap-2 font-semibold text-text-primary">
          <Keyboard size={16} />
          {t("keyboardShortcuts.title")}
        </div>
        <button
          onClick={onClose}
          className="hidden text-text-muted transition-colors hover:text-text-primary sm:inline-flex"
          aria-label={t("common.close")}
        >
          <X size={16} />
        </button>
      </DialogHead>

      <DialogBody className="pb-[20px]">
        <ul className="space-y-3">
          {SHORTCUTS.map(({ key, i18nKey }) => (
            <li key={key} className="flex items-center justify-between gap-4">
              <span className="text-sm text-text-secondary">{t(i18nKey)}</span>
              <kbd className="min-w-[28px] rounded border border-border bg-bg-elevated px-2 py-0.5 text-center font-mono text-[11.5px] text-text-primary shadow-sm">
                {key}
              </kbd>
            </li>
          ))}
        </ul>
      </DialogBody>
    </DialogShell>
  );
}
