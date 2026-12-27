"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check } from "lucide-react";
import { useI18n } from "@/lib/i18n/context";
import { LOCALE_META } from "@/lib/i18n/locales";
import { cn } from "@/lib/utils";
import { HEADER_PANEL_DROP } from "@/components/layout/header-portal";
import { useDismissable } from "@/lib/use-dismissable";

export function LanguageSwitcher({
  compact = false,
  variant = "plain",
}: {
  compact?: boolean;
  /** `segment` is one cell of the header tools pill: no border, no ground, the pill's height. */
  variant?: "plain" | "segment";
}) {
  const { locale, setLocale, availableLocales, t } = useI18n();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  /**
   * WHY THE MENU IS A PORTAL, and it is not a preference.
   *
   * In the header the switcher is one segment of a tools pill, and that pill is
   * `h-[28px] … overflow-hidden` so its segment grounds stop at the rounded ends. An absolutely
   * positioned child of a 28px clipping box is a 28px child: the menu opened at its full 160×670
   * with all 22 languages in it and NONE of it was on screen, which reads as a dead button rather
   * than a clipped one. Measured that way — the element existed, was visible, had opacity 1 and
   * z-50, and `overflow: hidden` two levels up was the whole story.
   *
   * Fixed coordinates taken from the button, so no ancestor can clip it and no ancestor's
   * transform can move it.
   */
  const [pos, setPos] = useState<{ top: number; right: number; maxH: number } | null>(null);

  const place = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const top = r.bottom + HEADER_PANEL_DROP;
    setPos({
      top,
      right: Math.max(8, window.innerWidth - r.right),
      maxH: Math.max(180, window.innerHeight - top - 12),
    });
  }, []);

  useEffect(() => {
    if (!open) return;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  // The menu is portalled out of `ref`, so "inside" is genuinely both elements.
  useDismissable({ open, onClose: () => setOpen(false), inside: [ref, menuRef] });

  return (
    <div className={cn("relative", variant === "segment" && "h-full")} ref={ref}>
      <button
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "flex items-center gap-1.5 rounded-input",
          variant === "segment"
            ? "h-full min-w-[34px] justify-center px-[9px] text-[11.5px] font-semibold tracking-[0.04em] text-text-secondary hover:text-text-primary"
            : compact
              ? "h-9 px-2.5 border border-border bg-bg-surface label-micro hover:text-text-primary hover:border-border-strong"
              : // `text-muted`, which is the ink the chrome row sets on itself. This variant set
                // `text-subtle` and so put two inks in one row of five controls; where a control
                // and its row disagree, the row wins.
                //
                // 13, up from 11.5 — the chrome row went one notch up on 11 September 2026 and
                // this is the only TYPE in it. Her note: 11,5 → 13 is `--fs-duiding` → `--fs-rij`,
                // both rungs, so the ladder is untouched. It has no further step: above 13 comes
                // 17, and 17 is a card title.
                // ONLY THIS VARIANT. The `segment` branch above belongs to the report builder's
                // own band, which her table does not cover.
                "text-[13px] font-medium tracking-[0.06em] text-text-muted hover:text-text-primary",
        )}
        aria-label={t("language.select")}
        title={t("language.label")}
      >
        <span className="font-semibold uppercase leading-none">{locale}</span>
      </button>

      {open &&
        pos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={menuRef}
            style={{ position: "fixed", top: pos.top, right: pos.right, maxHeight: pos.maxH }}
            className="z-50 min-w-[160px] max-w-[calc(100vw-1rem)] overflow-y-auto overscroll-contain rounded-card border border-border bg-bg-surface py-1 shadow-lg"
          >
            {availableLocales.map((l) => (
              <button
                key={l}
                onClick={() => {
                  setLocale(l);
                  setOpen(false);
                }}
                className={cn(
                  "w-full flex items-center justify-between gap-3 px-3 py-1.5 text-sm transition-colors",
                  l === locale
                    ? "text-text-primary font-medium"
                    : "text-text-secondary hover:bg-bg-elevated",
                )}
              >
                {LOCALE_META[l].label}
                {l === locale && <Check size={13} className="text-brand" />}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </div>
  );
}
