"use client";

import { createContext, useContext } from "react";

/**
 * The drag listeners, travelling from the board down to the card's icon tile.
 *
 * Her A5 (v4.11): **the tile IS the grip.** A separate handle in the corner adds a control that
 * does nothing but move, beside a mark that is already the card's anchor — and her ijkpunt makes
 * that mark a real `<button aria-label="…, verplaatsen">` twelve times over.
 *
 * The board owns `useSortable` and the tile lives four components down inside whatever the card
 * chose to render, so the listeners cannot be passed as props without every card in the tree
 * forwarding something it has no business knowing about. Context carries them exactly as far as
 * they need to go: the board provides, `CardHeader` consumes, and a card that is not on the board
 * reads `null` and stays a plain marker. The accounts panel does the same for its account cards
 * (#1078, F40): it provides, `AccountCard`'s tile consumes.
 */
export interface DragHandle {
  props: React.HTMLAttributes<HTMLButtonElement> & { ref?: React.Ref<HTMLButtonElement> };
  label: string;
}

const DragHandleContext = createContext<DragHandle | null>(null);

export const DragHandleProvider = DragHandleContext.Provider;

/** `null` outside a draggable board — the tile then renders as the span it has always been. */
export function useDragHandle(): DragHandle | null {
  return useContext(DragHandleContext);
}
