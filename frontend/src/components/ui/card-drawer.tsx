"use client";

import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import { vorm, vormWeg } from "@/lib/motion";

/**
 * PATTERN C — the dashboard's only drawer, and the only one it may have.
 *
 * It hangs off the BOTTOM EDGE of its card: same ground, same hairline, no top border, and the
 * card gives up its bottom corners while it is open so the two read as one object that grew.
 * Nothing below it moves — the drawer lies OVER the content underneath, which is R10: opening a
 * detail may not push the page around under the reader's hand.
 *
 * Three things go wrong if the parts are changed, and all three have been seen:
 *
 *  1. **The negative spread on the shadow.** The drawer sits BEHIND its card (`z-index: -1`), so
 *     the card cannot cover the drawer's own blur. Without the −12px the blur washes up over the
 *     card's bottom edge and leaves a grey smear along it. That is a stacking problem wearing a
 *     shadow's clothes.
 *  2. **A drawer that pushes.** See R10 above.
 *  3. **Two drawers open at once.** The open drawer is ONE piece of dashboard state, not one per
 *     card — opening any drawer closes the last one. Kept per card, two cards could hang their
 *     panels over each other, and closing the covered one is a guess.
 */

interface DrawerState {
  /** The id of the single open drawer, or null. */
  openId: string | null;
  toggle: (id: string) => void;
  close: () => void;
}

const CardDrawerContext = createContext<DrawerState>({
  openId: null,
  toggle: () => {},
  close: () => {},
});

/** Wrap the dashboard once. Without it every drawer simply stays closed. */
export function CardDrawerProvider({ children }: { children: React.ReactNode }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const toggle = useCallback((id: string) => {
    setOpenId((prev) => (prev === id ? null : id));
  }, []);
  const close = useCallback(() => setOpenId(null), []);
  const value = useMemo(() => ({ openId, toggle, close }), [openId, toggle, close]);
  return <CardDrawerContext.Provider value={value}>{children}</CardDrawerContext.Provider>;
}

/** Which drawer is open, for a card that hosts SEVERAL (Begrotingen has three). */
export function useOpenDrawerId(): string | null {
  return useContext(CardDrawerContext).openId;
}

/** True while THIS card's drawer is the open one. */
export function useCardDrawer(id: string) {
  const { openId, toggle, close } = useContext(CardDrawerContext);
  return { open: openId === id, toggle: useCallback(() => toggle(id), [toggle, id]), close };
}

/**
 * The trigger: a full-width row with the sentence on the left and a chevron that turns 180° in
 * 180ms. It is the drawer's own summary line, so it says something even while closed.
 */
/**
 * `aria-controls` — what a screen reader is missing today.
 *
 * Measured across the board: fifteen of our triggers announce `aria-expanded` and nothing else,
 * so the reader hears that SOMETHING opened and never learns what. The pair is the fix — the
 * trigger names the panel, the panel carries the id — and both are optional here because the two
 * consumers of this shell sit behind the money guard and take their half through a patch.
 *
 * `leading-[normal]`, not the 1.5 the trigger inherits: her pattern-C row is 14px high on 11.5px
 * text and ours measured 18.25, which pushes the whole card down by four pixels. It sits here
 * rather than on each caller because pattern C is one component in her INTERACTIES and all six
 * drawers open from the same row.
 */
export function CardDrawerTrigger({
  controls,
  open,
  onToggle,
  children,
  className,
  empty,
}: {
  /** The id of the panel this opens — `aria-controls`. See the note above the component. */
  controls?: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
  className?: string;
  /**
   * Nothing behind this drawer — so it does not open, and the chevron is not drawn.
   *
   * Her v4.8 ruling, and her reason: a drawer that opens onto an em-dash promises content and
   * delivers a hole. The row keeps its sentence, because the sentence is still true; what goes is
   * the affordance, which was making a promise the data cannot keep. It stops being a button at
   * the same time — a control that exists but declines is worse than no control (R6).
   */
  empty?: boolean;
}) {
  if (empty) {
    return (
      <span
        className={cn(
          "flex w-full items-center justify-between gap-[10px] text-left text-[11.5px] leading-[normal] text-text-muted",
          className,
        )}
      >
        <span className="min-w-0">{children}</span>
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      aria-controls={controls}
      className={cn(
        "flex w-full items-center justify-between gap-[10px] text-left text-[11.5px] leading-[normal] text-text-muted",
        className,
      )}
    >
      <span className="min-w-0">{children}</span>
      <ChevronDown
        size={10}
        strokeWidth={1.7}
        aria-hidden
        className={cn(
          "flex-none transition-transform duration-[var(--t-kaart)]",
          open && "rotate-180",
        )}
      />
    </button>
  );
}

/**
 * The panel itself. Render it as the LAST child of a card that carries `relative`; the card also
 * needs `z-10` while open so it stays above its own drawer.
 */
export function CardDrawer({
  id,
  open,
  label,
  children,
}: {
  /** Pairs with the trigger's `aria-controls`, so the reader is told WHAT opened. */
  id?: string;
  open: boolean;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          id={id}
          role="region"
          aria-label={label}
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          /* 240 open, 160 CLOSED — her two numbers, and the asymmetry is the point: R10 says
             "dicht gaat altijd sneller dan open: je hebt al besloten". Ours took the same 240
             both ways, so every drawer on the board lingered exactly as long leaving as it took
             arriving. Framer reads `exit` from the variant that is leaving, so the duration has
             to be switched on `open` rather than set once. */
          transition={open ? vorm : vormWeg}
          className="absolute -left-px -right-px top-[calc(100%+1px)] z-[-1] flex flex-col gap-[9px] rounded-b-[14px] border border-t-0 border-[color:rgb(var(--card-line))] bg-bg-surface px-[var(--cp-x)] pb-[16px] pt-[13px]"
          style={{ boxShadow: "var(--shadow-lade)" }}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/** The card's own class while its drawer is open: it keeps the stack and loses its bottom corners. */
export function drawerOpenCardClass(open: boolean): string {
  return open ? "relative z-10 !rounded-b-none" : "relative";
}
