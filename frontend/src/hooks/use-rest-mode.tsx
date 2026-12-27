"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { onReaderPrefChange, writePreference } from "@/lib/reader-prefs";
import { REST_STORAGE_KEY, restFromStored } from "@/lib/rest";
import type { CardId } from "@/hooks/use-dashboard-config";

interface RestModeValue {
  /** Cards the reader chose to keep full in rest — the exception list, not the rule. */
  /** True when the dashboard is in its resting state (her "Zen"). */
  rest: boolean;
  setRest: (next: boolean) => void;
}

/**
 * THE STAGGER IS NOW A CSS VARIABLE, AND IT HAS A CEILING — `--d`, 0 / 35 / 70 by column.
 *
 * What was here was `delayFor(index)`: reading-order position x 12ms, capped at index 12, so
 * 0 -> 144ms. Two things were wrong with it. It was INERT — `CardDetail`'s `index` defaulted to
 * 0 and not one of the ~45 call sites ever passed it, so every detail block on the board faded on
 * the same frame and had done for as long as the prop existed. And reading order is the wrong
 * axis: the eye reads the board in COLUMNS, so a stagger that follows the DOM crosses the board
 * diagonally, which is a shape nobody is looking for.
 *
 * `SPEC/beweging.md` settles both: left 0, middle 35, right 70, "enough to see the board is one
 * thing and too little to wait for. Above 100ms it stops being a transition and becomes an
 * animation." The board writes it per column (`dashboard-masonry-board.tsx`) and the CSS reads
 * `var(--d)`, which also means the delay reaches step 3 (the card's skin) without any component
 * having to pass it along.
 */
export const ZEN_COLUMN_DELAY_MS = 35;

/* OUTSIDE THE PROVIDER there is no board to rest, so nothing rests: a card rendered on its own
   shows what it has. This is not the reader's default — that is Zen, and it lives in the provider
   below — and a test that renders a card without the provider is measuring the card, not Zen. */
const RestModeContext = createContext<RestModeValue>({
  rest: false,
  setRest: () => {},
});

export function useRestMode(): RestModeValue {
  return useContext(RestModeContext);
}

/**
 * Which card a subtree belongs to, so a card marked "keep full" can ignore the resting state
 * while its neighbours collapse.
 *
 * A context rather than a prop threaded through every card: the flag is read by CardDetail,
 * which sits several levels down inside components that otherwise have no idea they are on a
 * dashboard — passing it by hand would mean touching every one of them for a value none of
 * them uses.
 */
const CardIdContext = createContext<CardId | null>(null);
export const CardIdProvider = CardIdContext.Provider;

/**
 * Which card this subtree belongs to — `null` outside the board.
 *
 * The card menu needs it for the same reason `CardDetail` needs the rest flag: a card cannot
 * hide itself without being able to name itself, and the mechanism to hide had exactly one
 * caller (the customise modal) precisely because no card could.
 */
export function useCardId(): CardId | null {
  return useContext(CardIdContext);
}

/**
 * The set of cards the reader put on COMPACT, so a card can ask about itself.
 *
 * Kept beside rest rather than in its own file because the two answer one question — should this
 * card show its detail — and a card asking twice, in two places, is how the two drift apart.
 */
const CompactCardsContext = createContext<readonly CardId[]>([]);
export const CompactCardsProvider = CompactCardsContext.Provider;

/**
 * A CARD WITHOUT DATA STARTS COMPACT — her form (3) for #764, 20 September 2026: all fifteen
 * cards stay on, and a card that has nothing yet draws its compact geometry (head + the sentence
 * from the drawn empty state + the action, no drawing area) until its first figures arrive.
 *
 * A STATE, not a preference: nothing is saved, `DEFAULT_COMPACT` stays the reader's three, and the
 * card grows to its full form by itself on the day it has data — movement the reader caused, not
 * movement to be startled by. Where the reader set the card compact themselves, the preference
 * wins and the card stays compact. The card announces the state from `CardEmpty` itself, so the
 * fifteen card files need no change; the board stamps `data-compact` on the same wrapper that
 * carries the preference, and the CSS half is the one set of declarations for both.
 */
const EmptyCardsContext = createContext<(id: CardId, empty: boolean) => void>(() => {});
export const EmptyCardsProvider = EmptyCardsContext.Provider;

/** Called by `CardEmpty`: this card is empty while the caller is mounted. Outside a board — a card
 *  rendered alone, or in the band, which has no compact geometry — nothing listens. */
export function useMarkCardEmpty(active: boolean): void {
  const id = useContext(CardIdContext);
  const mark = useContext(EmptyCardsContext);
  useEffect(() => {
    if (!active || id === null) return;
    mark(id, true);
    return () => mark(id, false);
  }, [active, id, mark]);
}

/** True when THIS card should hide its detail: the board is resting, or the card is compact. */
export function useCardRest(): boolean {
  /* ONE state for the whole board — R17, and R15's per-card exception is gone with it. A card
     that must stay whole in rest does not mark anything as detail; Transacties is that card, and
     it is whole because its rows ARE its answer rather than because a switch was left on.

     COMPACT is not that exception returning. R15 was an exception on the RESTING state; this is
     the card's own size, set in the cards modal, and it holds whether the board rests or not. */
  const { rest } = useContext(RestModeContext);
  const compact = useContext(CompactCardsContext);
  const id = useContext(CardIdContext);
  return rest || (id !== null && compact.includes(id));
}

export function RestModeProvider({ children }: { children: React.ReactNode }) {
  // Starts at the DEFAULT — Zen, since 13 September 2026 — and is corrected after mount rather
  // than read during render: the value lives in localStorage, and reading it while rendering makes
  // the server and the first client pass disagree. Starting at the default means a fresh install
  // and every reader who never chose get the right first frame; the reader who chose "Everything"
  // pays one return out of Zen on load, the same cost the Zen reader paid in the other direction
  // while full was the default. The key lives in `lib/rest.ts` so the no-flash stamp in
  // `app/layout.tsx` can read it before the first paint, with the same rule.
  const [rest, setRestState] = useState(true);

  useEffect(() => {
    try {
      setRestState(restFromStored(window.localStorage.getItem(REST_STORAGE_KEY)));
    } catch {
      // storage can be blocked; the default is Zen
    }
  }, []);

  /* A reader-level choice since 30 aug 2026: Zen follows the reader to their phone rather than
     being re-chosen there. Fire-and-forget — nothing on this screen waits for a switch. */
  const setRest = useCallback((next: boolean) => {
    setRestState(next);
    void writePreference("dashboard.rest", next ? "1" : "0");
  }, []);

  /* And the reconcile has to reach the screen: without this the switch would keep this browser's
     old position until the next reload. */
  useEffect(
    () =>
      onReaderPrefChange((key, value) => {
        if (key === "dashboard.rest") setRestState(restFromStored(value));
      }),
    [],
  );

  // Stamped on the root so CSS can carry the parts that are not React's business — the tile
  // measure, the quieter card material, the room going still. Same shape as the theme switch.
  useEffect(() => {
    document.documentElement.dataset.rest = rest ? "on" : "off";
  }, [rest]);

  return <RestModeContext.Provider value={{ rest, setRest }}>{children}</RestModeContext.Provider>;
}
