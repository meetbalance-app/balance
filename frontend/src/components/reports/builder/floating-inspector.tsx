"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * The inspector, floating in the right margin beside the block it is about.
 *
 * WHY IT FLOATS AGAIN. Her section 3 says it does — "rechts de inspecteur: zweeft
 * (`position:fixed`) in de rechtermarge, bestaat alleen als er iets geselecteerd is" — and a lane
 * was tried instead because a floating panel of 308px does not clear a centred A4 below a window of
 * 1706. The lane paid for that with a worse fault than the one it fixed: the library sits in the
 * same lane, so selecting a block pushed the whole template list 547px down the screen. Measured on
 * the running builder at 1440: the search field stands at y=223 with nothing selected and at y=770
 * with a block selected. Her library "verandert nooit van inhoud, ook niet als je iets selecteert"
 * — and moving it half a screen is a bigger change than swapping its contents.
 *
 * WHY IT CAN MOVE. The owner's ruling of 2 September: "een zwevend venster dat je kunt verplaatsen
 * werkt beter, of iets aan de rechterkant, bij het blok waar je mee bezig bent. En dat mag buiten de
 * middenkolom staan. Voor een paneel dat je tijdelijk gebruikt geldt die regel niet — die geldt voor
 * het papier." That is what dissolves the arithmetic: the panel no longer has to fit in a reserved
 * lane inside the column, because the reader can put it wherever the paper is not.
 *
 * DRAGGING NEEDS NO CONTROL OF ITS OWN. A pointer-down anywhere on the panel that is not a field,
 * a button or a label starts the move; the cursor says so. A reader who never drags gets the
 * default place, which is the right margin at the height of the block that was clicked — so the
 * panel is useful without a mouse gesture, and the gesture is there for the window it does cover.
 */
export function FloatingInspector({
  anchorId,
  stacked,
  moved,
  onMove,
  width = 252,
  side = "right",
  children,
}: {
  /** The block this panel is about; its top edge is where the panel opens. */
  anchorId: string | null;
  /** Below her 1180 floor there is no right margin to float in — it becomes a strip at the foot. */
  stacked: boolean;
  /**
   * WHERE THE READER PUT IT, HELD ABOVE THIS COMPONENT ON PURPOSE.
   *
   * The panel exists only while a block is selected (her §3), so it unmounts on every deselect —
   * and holding the dragged position inside it meant the panel walked back over the numbers the
   * moment you clicked the next block. Moving it is the answer to a panel that covers something;
   * an answer that lasts one selection is not one.
   */
  moved: { x: number; y: number } | null;
  onMove: (at: { x: number; y: number } | null) => void;
  /**
   * TWO PANELS, ONE SHAPE. The inspector is 252 (see below); the drilldown draws a five-column
   * table of transactions and cannot be read at that width. The number is a parameter rather than
   * a second component, because a second component is how two floating panels come to disagree
   * about what a drag does and where the floor is.
   */
  width?: number;
  /**
   * WHICH MARGIN. The inspector lives in the right one. The drilldown opens on the LEFT, and the
   * reason is arithmetic rather than taste: clicking a figure also selects its block, so both
   * panels are on screen at once, and two panels in one margin is one panel covering the other.
   */
  side?: "left" | "right";
  children: ReactNode;
}) {
  /**
   * 252 AND 12, AND BOTH NUMBERS COME OFF THE SHEET RATHER THAN OFF THE PANEL.
   *
   * Her inspector is 284 wide in a 308px lane. A 284 panel hung on the right edge of a 1440 window
   * starts at 1140, and the sheet's text column ends at 1176 — so the default position covered the
   * last 36px of every table, which is exactly where a table right-aligns its amounts, and exactly
   * the fault her §28 predicted for a floating panel below 1706px. 252 wide with a 12px gap starts
   * at 1176: it lies on the sheet's blank right margin and touches no ink.
   *
   * BELOW ~1400 IT WILL COVER TEXT AGAIN and that is what the drag is for — the owner's ruling of
   * 2 September, that a panel you use for a moment may stand outside the column and be moved. The
   * paper does not yield: it stays at 100% and stays centred, because it serves the reader the
   * whole time and the panel only while a block is selected.
   */
  const WIDTH = width;
  const MARGIN = 12;

  /**
   * THE TOP OF THE PANEL MAY NOT CLIMB OVER THE CHROME THAT STAYS.
   *
   * The floor was 72 — clear of the brand bar and nothing else. Her band 2 and the page chips now
   * stand still while the paper scrolls, and a tall panel is pushed UP by the clamp that keeps its
   * foot on the screen: measured on `Uitgavenpatroon`, whose inspector is 782px, the panel opened
   * at y=106 and covered the chip row's right half, zoom control included. Read off the chip row
   * itself rather than written down, so the floor follows the chrome if the chrome changes height.
   */
  const chromeFloor = () => {
    const chip = document.querySelector("[data-page-chip]");
    const row = chip?.parentElement?.parentElement;
    const bottom = row?.getBoundingClientRect().bottom;
    return bottom && bottom > 0 ? Math.round(bottom) + 8 : 168;
  };
  const ref = useRef<HTMLDivElement | null>(null);
  const [anchor, setAnchor] = useState<{ x: number; y: number } | null>(null);
  const drag = useRef<{ dx: number; dy: number } | null>(null);

  /** Where the panel opens: the right margin, at the height of the block that was clicked. */
  useLayoutEffect(() => {
    if (stacked || !anchorId || moved) return;
    const block = document.querySelector(`[data-paper-page] [data-widget-id="${anchorId}"]`);
    const top = block ? block.getBoundingClientRect().top : 96;
    const height = ref.current?.offsetHeight ?? 320;
    const floor = chromeFloor();
    setAnchor({
      x:
        side === "left"
          ? MARGIN
          : Math.max(MARGIN, document.documentElement.clientWidth - WIDTH - MARGIN),
      y: Math.min(
        Math.max(floor, Math.round(top)),
        Math.max(floor, window.innerHeight - height - MARGIN),
      ),
    });
  }, [anchorId, stacked, moved, side, WIDTH]);

  /** A window that shrinks under a moved panel would otherwise leave it half outside. */
  useEffect(() => {
    if (stacked) return;
    const clamp = () => {
      const height = ref.current?.offsetHeight ?? 320;
      const floor = chromeFloor();
      const fit = (p: { x: number; y: number }) => ({
        x: Math.min(
          Math.max(MARGIN, p.x),
          Math.max(MARGIN, document.documentElement.clientWidth - WIDTH - MARGIN),
        ),
        y: Math.min(Math.max(floor, p.y), Math.max(floor, window.innerHeight - height - MARGIN)),
      });
      if (moved) onMove(fit(moved));
      setAnchor((p) => (p ? fit(p) : p));
    };
    window.addEventListener("resize", clamp);
    return () => window.removeEventListener("resize", clamp);
  }, [stacked, moved, onMove, WIDTH]);

  const onPointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (stacked) return;
      const target = event.target as HTMLElement;
      /**
       * A PRESS THAT DID NOT LAND ON THIS PANEL IS NOT A DRAG OF THIS PANEL.
       *
       * React routes events through the REACT tree, not the DOM tree — so a dropdown this panel
       * renders, which the Select portals to `document.body`, still fires this handler. The panel
       * then took `setPointerCapture` for a press that happened somewhere else entirely, and every
       * later pointer event retargeted to the panel: the option under the pointer never received
       * its `pointerup`, so it never committed.
       *
       * MEASURED ON :3010, 2 September. The inspector's data-source menu could not be used with a
       * mouse at all — sixteen items, none of them choosable, the menu staying open after every
       * click — while the KEYBOARD changed the value on the first try. The event log is what named
       * it: `pointerdown` reached the option, `setPointerCapture by div.z-30.rounded-card.border`
       * followed, and `pointerup` arrived at the panel instead. The owner had already reported the
       * symptom, in Dutch, as menus full of "opties die niet gekozen kunnen worden".
       *
       * (The apostrophe in his own word for those menus is left out of the quotation on purpose:
       * the English-only gate blanks quoted spans to allow them, and a lone apostrophe inside one
       * runs the pairing out of step so the whole comment reads as Dutch prose.)
       *
       * The DOM is the authority on where a press physically landed, so this asks the DOM. It
       * covers every overlay this panel will ever render, not only the one that was measured.
       */
      if (!ref.current?.contains(target)) return;
      if (target.closest("input,textarea,select,button,label,a,[role=button],[role=option]"))
        return;
      const box = ref.current?.getBoundingClientRect();
      if (!box) return;
      drag.current = { dx: event.clientX - box.left, dy: event.clientY - box.top };
      (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    },
    [stacked],
  );

  const onPointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const held = drag.current;
      if (!held) return;
      const height = ref.current?.offsetHeight ?? 320;
      onMove({
        x: Math.min(
          Math.max(MARGIN, event.clientX - held.dx),
          Math.max(MARGIN, document.documentElement.clientWidth - WIDTH - MARGIN),
        ),
        /* A DRAG MAY GO HIGHER THAN THE OPENING FLOOR — the reader is holding it, and a panel that
         refuses to follow the pointer reads as broken. It may not leave the window. */
        y: Math.min(
          Math.max(8, event.clientY - held.dy),
          Math.max(8, window.innerHeight - height - MARGIN),
        ),
      });
    },
    [onMove, WIDTH],
  );

  const onPointerUp = useCallback(() => {
    drag.current = null;
  }, []);

  const at = moved ?? anchor;

  return (
    <div
      ref={ref}
      data-inspector-rail={stacked ? "strip" : "float"}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      /* R26: A FLOATING SURFACE STANDS ON THE OVERLAY GROUND, NEVER ON A CARD. This opened as a
         `card` with an overlay shadow, and `check-floating-ground.mjs` refused it — rightly: in
         dark the overlay ground is lighter than every card ground, so a panel painted like a card
         is the same colour as the paper it rises over and reads as having landed. Stacked it is a
         strip fixed to the foot of the window and not floating over anything, so it keeps the card
         ground the rail's other panels have. */
      className={cn(
        "z-30 rounded-card border border-[color:rgb(var(--card-line))] p-[14px]",
        stacked
          ? "card fixed inset-x-0 bottom-0 max-h-[40vh] overflow-y-auto rounded-b-none"
          : "op-overlay fixed cursor-grab overflow-y-auto bg-bg-overlay shadow-overlay",
      )}
      style={
        stacked
          ? undefined
          : {
              width: WIDTH,
              left: at?.x ?? MARGIN,
              top: at?.y ?? 96,
              maxHeight: `calc(100vh - ${(at?.y ?? 96) + MARGIN}px)`,
            }
      }
    >
      {children}
    </div>
  );
}
