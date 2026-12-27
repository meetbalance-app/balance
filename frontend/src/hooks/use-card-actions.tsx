"use client";

import { createContext, useContext } from "react";

import type { CardId } from "@/hooks/use-dashboard-config";

/**
 * What a card's `⋯` can do — her A6, provided by the board and read by any card.
 *
 * The two standing items are the same on every card, which is the whole ruling: one direct action
 * per card would make the same mark mean something different everywhere and leave the reader
 * guessing. Both live on the page (the config setters and the modal's open state), and a card
 * four levels down cannot reach either without every component in between forwarding a callback
 * it has no use for.
 */
export interface CardActions {
  hide: (id: CardId) => void;
  customise: () => void;
}

const CardActionsContext = createContext<CardActions | null>(null);

export const CardActionsProvider = CardActionsContext.Provider;

/** `null` outside the board — a card that cannot be hidden simply renders no menu. */
export function useCardActions(): CardActions | null {
  return useContext(CardActionsContext);
}
