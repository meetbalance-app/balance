"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  DndContext,
  DragOverlay,
  defaultDropAnimationSideEffects,
  PointerSensor,
  KeyboardSensor,
  useSensor,
  useSensors,
  useDraggable,
  useDroppable,
  closestCorners,
  type DragStartEvent,
  type DragMoveEvent,
  type DragEndEvent,
} from "@dnd-kit/core";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { MAX_COLUMNS, mergeColumns, type CardId } from "@/hooks/use-dashboard-config";
import { useCardLabels } from "@/hooks/use-card-labels";
import { CardIdProvider, EmptyCardsProvider, ZEN_COLUMN_DELAY_MS } from "@/hooks/use-rest-mode";
import { DragHandleProvider } from "@/hooks/use-drag-handle";
import { useUndoToast } from "@/components/ui/undo-toast";
import { EASE, T } from "@/lib/motion";

interface Props {
  /** The canonical MAX_COLUMNS arrangement (incl. hidden cards). */
  columns: CardId[][];
  /** Current viewport column count (1/2/3). Drag is only enabled at the full layout. */
  columnCount: number;
  isVisible: (id: CardId) => boolean;
  /** Her K1 · whether this card is set to half height. Stamped on the item so the CSS half of
   *  compact needs no change inside fifteen cards. */
  isCompact?: (id: CardId) => boolean;
  renderCard: (id: CardId) => ReactNode;
  /** Returns whether the new arrangement will survive a reload — the bar below says so. */
  onColumnsChange: (columns: CardId[][]) => Promise<boolean>;
}

/**
 * HER COLUMNS ARE NOT EQUAL: 1.16fr · 1.06fr · 1fr, measured off her board.
 *
 * Three equal columns is the obvious thing and it is not what she drew — the leftmost column is
 * 16% wider than the rightmost, which is what lets a row list breathe on the left while the
 * compact cards on the right stay compact. Measured, her columns come out 441.7 / 403.6 / 380.8;
 * ours were 437.3 three times.
 */
const COLUMN_RATIO = [1.16, 1.06, 1];

/**
 * ZEN'S STAGGER — `--d`, one value per COLUMN, with her ceiling: 0 / 35 / 70.
 *
 * The eye reads this board in columns, so the stagger has to travel across it the same way. What
 * it replaces was a per-card delay keyed on reading order, which crossed the board diagonally —
 * and which never ran at all, because nothing passed the index it needed.
 *
 * On the wrapper rather than on each card, so every step of the Zen table inherits the same
 * value: the detail's fade, the row collapsing, and the card's own skin all read `var(--d)`.
 */
function zenDelay(index: number): React.CSSProperties {
  return { "--d": `${Math.min(index, 2) * ZEN_COLUMN_DELAY_MS}ms` } as React.CSSProperties;
}

/** Where the card would land: above the card at `index` in column `col`, or below the last one. */
type Insert = { col: number; index: number } | null;

/**
 * THE INSERT LINE — 2px in `--c-accent`, in the middle of the gap.
 *
 * Absolutely positioned so that drawing it moves NOTHING. A 2px element in the column's flow
 * would push everything below it down by 2px plus one more `--sg` gap, which is the board
 * shifting under the reader's hand — the one thing this whole change exists to stop.
 */
function InsertLine({ where }: { where: "above" | "below" }) {
  return (
    <div
      aria-hidden
      data-insert-line
      className={cn(
        "pointer-events-none absolute left-0 right-0 h-[2px] rounded-full bg-accent",
        where === "above" ? "top-[calc(-1*var(--sg)/2-1px)]" : "bottom-[calc(-1*var(--sg)/2-1px)]",
      )}
    />
  );
}

/**
 * A card on the board: draggable by its tile, and a drop target for the card in someone's hand.
 *
 * NOT sortable any more, and that is the whole change. `useSortable` shifts every neighbour to
 * open a gap, which is exactly what her v4.8 decision drops: with fifteen cards in three columns
 * a crossing at a column boundary rearranges two columns at once, so you are aiming at a target
 * that is itself moving. The board stands still and one 2px line says where it lands.
 *
 * The price is stated in her own note: a line does not say how BIG the gap will be. That is what
 * a hollow would have added, and a hollow has to be opened by the neighbours moving aside.
 */
function BoardCard({
  id,
  dragLabel,
  insert,
  isLast,
  register,
  compact,
  markEmpty,
  children,
}: {
  id: CardId;
  dragLabel: string;
  insert: "above" | "below" | null;
  isLast: boolean;
  register: (id: CardId, node: HTMLElement | null) => void;
  compact: boolean;
  markEmpty: (id: CardId, empty: boolean) => void;
  children: ReactNode;
}) {
  const { attributes, listeners, setNodeRef: setDragRef, isDragging } = useDraggable({ id });
  const { setNodeRef: setDropRef } = useDroppable({ id });
  const setNodeRef = useCallback(
    (node: HTMLElement | null) => {
      setDragRef(node);
      setDropRef(node);
      register(id, node);
    },
    [setDragRef, setDropRef, register, id],
  );
  return (
    <div
      ref={setNodeRef}
      id={`widget-${id}`}
      /* THE ONE LEFT BEHIND, at .35. The source place stays open at its own height and shows a
         faded copy, so you can see where you came from and the column does not close under your
         hand. What follows the cursor is the raised card in the overlay. */
      className={cn(
        "group/card relative empty:hidden",
        isDragging && "opacity-[0.35] transition-none",
      )}
      /* `data-kaart` is what R9's container queries hang off, and until now NOTHING emitted it —
        `globals.css` had been selecting on it since the hover rules were written, so those never
        matched either. One attribute, on the one wrapper every masonry card passes through. */
      data-kaart={id}
      /* K1 · the card's own size, stamped on the one wrapper every masonry card passes through —
        the same place `data-kaart` sits, and for the same reason: the CSS half of compact then
        needs no change inside fifteen cards. */
      data-compact={compact ? "on" : undefined}
      data-dragging={isDragging ? "true" : undefined}
    >
      {insert === "above" && <InsertLine where="above" />}
      {insert === "below" && isLast && <InsertLine where="below" />}
      {/* NO separate grip. Her A5: the icon TILE is the handle, so the listeners travel down to
        `CardHeader` through context instead of a floating button in the corner. Our
        reachability fix is not lost — it moves inside: the tile is a real `<button>`, in the tab
        order, focusable, and visible on touch because it is the card's own mark rather than
        something revealed by a pointer that a phone does not have. */}
      <DragHandleProvider value={{ props: { ...attributes, ...listeners }, label: dragLabel }}>
        <EmptyCardsProvider value={markEmpty}>{children}</EmptyCardsProvider>
      </DragHandleProvider>
    </div>
  );
}

/** One masonry column, the same in the arranging and the read-only board (R9, below). */
const MASONRY_COLUMN = "flex min-w-[280px] flex-col gap-[var(--sg)]";

function DroppableColumn({ index, children }: { index: number; children: ReactNode }) {
  const { setNodeRef } = useDroppable({ id: `col-${index}` });
  return (
    /* R9: a card has a floor of 280. Below it the column folds away rather than squeezing the
      card (a card narrower than its own answer is not a smaller card, it is a broken one). The
      ceiling it used to carry (460) is the board's job now: the content container stops at 1300,
      so three columns never pass about 440, and one or two columns fill the board to the same
      right edge as the rows above them instead of leaving the slack as an empty strip. */
    <div
      ref={setNodeRef}
      className={MASONRY_COLUMN}
      style={{ flex: `${COLUMN_RATIO[index] ?? 1} 1 0`, ...zenDelay(index) }}
    >
      {children}
    </div>
  );
}

/** Locate which column index a card id currently sits in. */
function columnOf(cols: CardId[][], id: CardId): number {
  return cols.findIndex((c) => c.includes(id));
}

export function DashboardMasonryBoard({
  columns,
  columnCount,
  isVisible,
  isCompact,
  renderCard,
  onColumnsChange,
}: Props) {
  const t = useT();
  const cardLabels = useCardLabels();
  const showUndo = useUndoToast();
  const dragEnabled = columnCount === MAX_COLUMNS;

  /* THE CARDS THAT HAVE NOTHING YET — her form (3) for #764. `CardEmpty` marks its card while it
     is mounted, and the wrapper below stamps the same `data-compact` the reader's preference
     stamps, so an empty card takes the compact geometry without anything being saved: the mark
     leaves with the empty state on the day the card has data. The preference wins over the
     state, so a card the reader set compact stays compact whatever it holds. */
  const [emptyCards, setEmptyCards] = useState<ReadonlyMap<CardId, number>>(() => new Map());
  /* COUNTED, not a set: while a card is being dragged the overlay renders a second copy of it,
     and that copy's empty state leaves on the drop — a set would have unmarked the card that is
     still on the board. */
  const markEmpty = useCallback((id: CardId, empty: boolean) => {
    setEmptyCards((prev) => {
      const count = (prev.get(id) ?? 0) + (empty ? 1 : -1);
      const next = new Map(prev);
      if (count > 0) next.set(id, count);
      else next.delete(id);
      return next;
    });
  }, []);
  const compactFor = useCallback(
    (id: CardId) => (isCompact?.(id) ?? false) || emptyCards.has(id),
    [isCompact, emptyCards],
  );

  // Visible-only view of the canonical columns (hidden cards are tracked but not shown/dragged).
  const visibleColumns = useMemo(
    () => columns.map((col) => col.filter(isVisible)),
    [columns, isVisible],
  );

  /* dnd-kit hands the announcements a raw id; both helpers turn it back into something a person
     can hear. `positionOf` counts across the whole board in reading order, the same order R6b
     composes for the visible position — a column number would be meaningless, because columns
     fold to one at a narrower viewport. */
  const nameOf = useCallback(
    (id: string | number) => cardLabels[id as CardId] ?? String(id),
    [cardLabels],
  );
  const positionOf = useCallback(
    (id: string | number) => visibleColumns.flat().indexOf(id as CardId) + 1,
    [visibleColumns],
  );

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    /* dnd-kit's own keyboard coordinates, not the sortable package's. Sortable's getter walks
       between SORTABLE items and there are none left; the default moves the pointer in steps and
       lets the same collision detection decide, which is what the line already follows. */
    useSensor(KeyboardSensor),
  );

  const [activeId, setActiveId] = useState<CardId | null>(null);
  const [insert, setInsert] = useState<Insert>(null);
  /* The pointer's Y, rebuilt from the activator plus dnd-kit's delta. `onDragMove` is the only
     hook that carries BOTH the delta and the current droppable, and the pointer is what decides
     above-or-below — the dragged card's own centre is metres away from the hand on a tall card. */
  const startY = useRef(0);
  /* The drop is ONE motion of 240ms in which everything lands on the same frame — the card
     travels from your hand, the leftover fades, the source gap closes, the neighbours slide and
     the line fades. Two beats would show one action twice. "The board stands still" governs the
     DRAG, when you are aiming; after you let go there is nothing left to aim at and the board
     must move — the gap has to close and the target has to make room. */
  const nodes = useRef(new Map<CardId, HTMLElement>());
  const wasAt = useRef<Map<CardId, DOMRect> | null>(null);
  /* The line LEAVING is drawn detached, at the coordinates it had on the frame you released.
     Fading it in place cannot work: the card it hangs off is one of the ones sliding to a new
     position, and the board re-renders under it — React unmounts the line before the fade has a
     chance to run, so it vanished on the release frame instead of going with everything else. */
  const [ghostLine, setGhostLine] = useState<{ top: number; left: number; width: number } | null>(
    null,
  );

  const register = useCallback((id: CardId, node: HTMLElement | null) => {
    if (node) nodes.current.set(id, node);
    else nodes.current.delete(id);
  }, []);

  const reducedMotion = () =>
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

  /* FLIP, and it has to be FLIP: the neighbours move because the flex column reflows, not
     because anything transforms them, so there is nothing for a CSS transition to interpolate.
     Measure where they were, put them back there with a transform, then let that transform
     unwind over the same 240ms as the card in the overlay. (160ms was this file's number until
     #320 moved the rung on 2026-08-09, and both sentences kept saying it.) */
  useLayoutEffect(() => {
    const prev = wasAt.current;
    wasAt.current = null;
    if (!prev) return;
    for (const [id, el] of nodes.current) {
      const was = prev.get(id);
      if (!was) continue;
      const now = el.getBoundingClientRect();
      const dx = was.left - now.left;
      const dy = was.top - now.top;
      if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) continue;
      el.style.transition = "none";
      el.style.transform = `translate(${dx}px, ${dy}px)`;
      requestAnimationFrame(() => {
        el.style.transition = "transform var(--t-lade) var(--ease)";
        el.style.transform = "";
      });
    }
  }, [visibleColumns]);

  /**
   * WHAT THE LIVE REGION SAYS. dnd-kit mounts the region itself, so the announcements were
   * there — in English, in every one of the twenty-two languages, and naming `active.id` and
   * `over.id`: a reader who cannot see the board was told "Picked up draggable item
   * category_trend" and later "over droppable area 2". Two internal identifiers and a
   * hard-coded language, on the one surface that exists only for people who cannot see the
   * result.
   *
   * The card NAMES already live in `useCardLabels` — the same map the customise modal uses, kept
   * shared for exactly this reason — and the position is the one R6b composes here rather than
   * baking into the markup.
   */
  const announcements = useMemo(
    () => ({
      onDragStart: ({ active }: { active: { id: string | number } }) =>
        t("dashboard.drag.dragStart", { card: nameOf(active.id) }),
      onDragOver: ({
        active,
        over,
      }: {
        active: { id: string | number };
        over: { id: string | number } | null;
      }) =>
        over
          ? t("dashboard.drag.dragOver", { card: nameOf(active.id), position: positionOf(over.id) })
          : undefined,
      onDragEnd: ({
        active,
        over,
      }: {
        active: { id: string | number };
        over: { id: string | number } | null;
      }) =>
        over
          ? t("dashboard.drag.dragEnd", { card: nameOf(active.id), position: positionOf(over.id) })
          : undefined,
      onDragCancel: ({ active }: { active: { id: string | number } }) =>
        t("dashboard.drag.dragCancel", { card: nameOf(active.id) }),
    }),
    [t, nameOf, positionOf],
  );

  if (!dragEnabled) {
    // Narrow viewport: render a read-only merged layout (arrange on desktop).
    return (
      <div data-masonry className="flex items-start gap-[11px]">
        {mergeColumns(visibleColumns, columnCount).map((col, ci) => (
          <div
            key={ci}
            className={MASONRY_COLUMN}
            style={{ flex: `${COLUMN_RATIO[ci] ?? 1} 1 0`, ...zenDelay(ci) }}
          >
            {col.map((id) => (
              <div
                key={id}
                id={`widget-${id}`}
                data-compact={compactFor(id) ? "on" : undefined}
                className="empty:hidden"
              >
                <CardIdProvider value={id}>
                  <EmptyCardsProvider value={markEmpty}>{renderCard(id)}</EmptyCardsProvider>
                </CardIdProvider>
              </div>
            ))}
          </div>
        ))}
      </div>
    );
  }

  // Resolve the target column index from a droppable id (a card id or a `col-N` container id).
  const resolveColumn = (overId: string): number =>
    overId.startsWith("col-")
      ? Number(overId.slice(4))
      : columnOf(visibleColumns, overId as CardId);

  const handleDragStart = (e: DragStartEvent) => {
    const ev = e.activatorEvent as PointerEvent | KeyboardEvent;
    startY.current = "clientY" in ev ? ev.clientY : 0;
    setActiveId(e.active.id as CardId);
    setInsert(null);
  };

  /* Only when the gap actually changes. `{col, index}` is a fresh object on every pointer move,
     so React could never bail out: the whole board re-rendered a few hundred times per drag for
     a line that moves perhaps ten times. Nothing about the answer changes — the hand simply
     stops competing with React for the frame. */
  const moveLine = (next: Insert) =>
    setInsert((prev) => (prev?.col === next?.col && prev?.index === next?.index ? prev : next));

  /**
   * WHERE THE LINE GOES, and nothing else. No state on the board changes during a drag — this
   * only decides which gap gets the 2px line.
   */
  const handleDragMove = (e: DragMoveEvent) => {
    const { over, delta } = e;
    if (!over) {
      moveLine(null);
      return;
    }
    const overId = String(over.id);
    const col = resolveColumn(overId);
    if (col === -1) {
      moveLine(null);
      return;
    }
    const ids = visibleColumns[col] ?? [];
    if (overId.startsWith("col-")) {
      // The column itself, below the last card — the only place the empty end can be named.
      moveLine({ col, index: ids.length });
      return;
    }
    const idx = ids.indexOf(overId as CardId);
    if (idx === -1) {
      moveLine(null);
      return;
    }
    const pointerY = startY.current + delta.y;
    const mid = over.rect.top + over.rect.height / 2;
    moveLine({ col, index: pointerY < mid ? idx : idx + 1 });
  };

  const persist = (cols: CardId[][]): Promise<boolean> => {
    // Re-attach hidden cards to their original column so toggling them back on restores them.
    const full = cols.map((visCol, i) => [
      ...visCol,
      ...(columns[i] ?? []).filter((id) => !isVisible(id)),
    ]);
    return onColumnsChange(full);
  };

  const handleDragEnd = async (e: DragEndEvent) => {
    const id = e.active.id as CardId;
    const target = insert;
    setActiveId(null);
    const line = document.querySelector("[data-insert-line]")?.getBoundingClientRect();
    if (line && !reducedMotion()) {
      setGhostLine({ top: line.top, left: line.left, width: line.width });
      window.setTimeout(() => setGhostLine(null), 220);
    }
    setInsert(null);
    if (!target) return;

    const from = columnOf(visibleColumns, id);
    if (from === -1) return;
    const fromIdx = (visibleColumns[from] ?? []).indexOf(id);
    // Removing first shifts every index after it, so a move DOWN inside one column lands one
    // place short without this. Dropping onto its own two neighbouring gaps is not a move.
    let index = target.index;
    if (from === target.col) {
      if (index === fromIdx || index === fromIdx + 1) return;
      if (index > fromIdx) index -= 1;
    }
    // Every card EXCEPT the one that was carried: that one arrives from the overlay, not from
    // its old place, which is the difference between travelling from your hand and teleporting.
    if (!reducedMotion()) {
      const m = new Map<CardId, DOMRect>();
      for (const [key, el] of nodes.current) {
        if (key !== id) m.set(key, el.getBoundingClientRect());
      }
      wasAt.current = m;
    }
    const next = visibleColumns.map((c) => c.filter((x) => x !== id));
    (next[target.col] ??= []).splice(index, 0, id);
    const saved = await persist(next);

    /* R14 — moving a card is data, so it can be taken back. The undo is built from the board as
       it was BEFORE the move, in the same tick, which is the sequencing half of that rule. */
    const before = visibleColumns;
    showUndo({
      /* And it says so when the arrangement was not stored: a drag that the next load undoes is
         the case this bar would otherwise confirm. */
      message: saved
        ? t("dashboard.drag.moved", { card: cardLabels[id] })
        : `${t("dashboard.drag.moved", { card: cardLabels[id] })} · ${t("dashboard.customize.notRemembered")}`,
      onUndo: () => persist(before),
      mergeKey: "card-move",
      mergedMessage: (count) => t("dashboard.drag.movedCount", { count }),
    });
  };

  return (
    <DndContext
      sensors={sensors}
      accessibility={{ announcements }}
      collisionDetection={closestCorners}
      onDragStart={handleDragStart}
      onDragMove={handleDragMove}
      onDragEnd={handleDragEnd}
      onDragCancel={() => {
        setActiveId(null);
        setInsert(null);
      }}
    >
      <div data-masonry className="flex items-start gap-[11px]">
        {visibleColumns.map((col, ci) => (
          <DroppableColumn key={ci} index={ci}>
            {col.map((id, i) => (
              /* R6b: the position is composed HERE, not baked into the markup. A card's place
                depends on the layout — three columns fold to one at a narrower viewport, and
                every drag renumbers the rest — so a position written down anywhere else is
                invented data that is wrong the moment the row falls differently. No column
                number either: columns are not a fixed unit in this grid. */
              <BoardCard
                key={id}
                id={id}
                isLast={i === col.length - 1}
                compact={compactFor(id)}
                markEmpty={markEmpty}
                register={register}
                insert={
                  insert?.col !== ci
                    ? null
                    : insert.index === i
                      ? "above"
                      : insert.index === col.length && i === col.length - 1
                        ? "below"
                        : null
                }
                dragLabel={t("dashboard.customize.dragToReorderAt", {
                  card: cardLabels[id],
                  index: i + 1,
                  total: col.length,
                })}
              >
                <CardIdProvider value={id}>{renderCard(id)}</CardIdProvider>
              </BoardCard>
            ))}
          </DroppableColumn>
        ))}
      </div>
      {/* THE CARD IN YOUR HAND, and the only thing on the board that moves. It comes off the
          board with `--shadow-drag`, 1.2 degrees and 1.02 — her drag study's lift, which
          `toestanden.json` had dropped to "the shadow and nothing further" and which the owner
          has put back. It contradicts that cell, not her reasoning: v4.8 stops the BOARD from
          moving so you can aim, and this turns the one element that is already exempt.

          It has to unwind, or the card lands crooked and snaps straight a frame later. Freeze
          the lifted transform, drop the animation, and let the next frame carry it back to flat
          over the same `--t-lade` as the fall — so the card, the neighbours, the leftover
          and the line all arrive square on the same frame. */}
      <DragOverlay
        dropAnimation={
          reducedMotion()
            ? null
            : {
                /* `T.lade`, NOT `T.vorm`. The comment above has always promised that the card,
                   its neighbours, the leftover and the line "all arrive square on the same frame",
                   and they did not: the fall ran 560ms while the unwind below runs on `--t-lade`
                   (240ms), so the two halves of one drop were 320ms apart on every gesture. The
                   token list settles which rung is right — `--t-lade: 240ms` is annotated "a
                   drawer opening, A CARD BEING SET DOWN", and `--t-vorm` is "geometry that is not
                   a drawer". A drop is a card being set down. */
                duration: T.lade * 1000,
                easing: `cubic-bezier(${EASE.join(",")})`,
                sideEffects: (args) => {
                  const cleanup = defaultDropAnimationSideEffects({
                    // The card underneath is invisible for the length of the fall, so the
                    // overlay IS the card until it lands. Without this you see both at once and
                    // the thing that arrives is not the thing you were holding.
                    styles: { active: { opacity: "0" } },
                  })(args);
                  const root = args.dragOverlay.node;
                  const lifted = (
                    root.matches("[data-lift]") ? root : root.querySelector("[data-lift]")
                  ) as HTMLElement | null;
                  if (lifted) {
                    lifted.style.transform = "rotate(1.2deg) scale(1.02)";
                    lifted.style.animation = "none";
                    requestAnimationFrame(() => {
                      lifted.style.transition = "transform var(--t-lade) var(--ease)";
                      lifted.style.transform = "none";
                    });
                  }
                  return cleanup;
                },
              }
        }
      >
        {activeId ? (
          <div
            data-lift
            data-compact={compactFor(activeId) ? "on" : undefined}
            style={{ boxShadow: "var(--shadow-drag)", cursor: "grabbing", willChange: "transform" }}
            className="rounded-card animate-card-lift"
          >
            <CardIdProvider value={activeId}>{renderCard(activeId)}</CardIdProvider>
          </div>
        ) : null}
      </DragOverlay>
      {ghostLine && (
        <div
          aria-hidden
          className="pointer-events-none fixed z-30 h-[2px] rounded-full bg-accent animate-line-out"
          style={{ top: ghostLine.top, left: ghostLine.left, width: ghostLine.width }}
        />
      )}
    </DndContext>
  );
}
