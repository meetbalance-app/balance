"use client";

import { useEffect, useRef, useState } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/**
 * PROVENANCE ON A WORD, not in a box.
 *
 * Two cards carried their rate provenance in an ⓘ block on the elevated ground — the same block
 * her Prognose uses. Hers earns it: "Op zes maanden geschiedenis. Twee vaste lasten zijn nog niet
 * afgeschreven" is a finding about THIS reader's data and it changes. The two here are static:
 * the same sentence, every render, forever. A permanent notice in a shape that means "read this"
 * teaches the reader to stop reading it, and it costs the card ~40px of height for as long as it
 * stands. Owner's ruling of 7 August 2026: they come out.
 *
 * Where they go is her own pattern rather than an invention — the dotted word on Prognose, where
 * `betrouwbaarheid` opens what the figure rests on. Her reason there applies here word for word:
 * a figure with no provenance is a figure to distrust, so the explanation must be reachable from
 * the place the figure is read. Costing no height and appearing only when asked for is what makes
 * it right for a sentence that never changes.
 */
export function SourceNote({ word, children }: { word: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const closeTimer = useRef<number | null>(null);

  function openNow() {
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
    setOpen(true);
  }

  /**
   * 120ms, and the number is not taste. The panel opens 8px under the word, so a reader crossing
   * into it leaves the trigger for a frame or two first; at 0ms whether the panel survives that
   * gap depends on which event the browser delivers first, which is a coin flip that reads as
   * flicker. Long enough to cross 8px, short enough not to feel sticky.
   */
  function closeSoon() {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current);
    closeTimer.current = window.setTimeout(() => {
      setOpen(false);
      closeTimer.current = null;
    }, 120);
  }

  useEffect(
    () => () => {
      if (closeTimer.current !== null) window.clearTimeout(closeTimer.current);
    },
    [],
  );

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          onMouseEnter={openNow}
          onMouseLeave={closeSoon}
          onFocus={openNow}
          onBlur={closeSoon}
          className="cursor-help underline decoration-dotted decoration-from-font underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
        >
          {word}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={8}
        className="w-[min(95vw,300px)] p-3 text-[11.5px] leading-[1.5] text-text-secondary"
        /* A hover popover must not take the focus. Radix moves it into the panel on open, which
          blurs the word, schedules the close, unmounts and hands focus back — which opens it
          again. The keyboard path does not want it either: focus the word, read the panel. */
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
        onMouseEnter={openNow}
        onMouseLeave={closeSoon}
      >
        {children}
      </PopoverContent>
    </Popover>
  );
}
