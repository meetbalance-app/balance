"use client";

import { createContext, useContext } from "react";

/**
 * The way from a notification to the accounts panel (#1182).
 *
 * The panel's open state belongs to the dashboard page; the notifications are rendered inside
 * it but three components down, with nothing to hand back but a click. The shape the old
 * categorize door had (gone with #1313): a context that carries one function, provided where
 * the state lives, read where the sentence is. Null where no page provides it — the phone's
 * notification sheet hangs off the header, not the board — and the sentence then stands without
 * its door rather than with a dead one.
 */
const OpenAccountsPanelContext = createContext<(() => void) | null>(null);

export function AccountsPanelDoorProvider({
  open,
  children,
}: {
  open: () => void;
  children: React.ReactNode;
}) {
  return (
    <OpenAccountsPanelContext.Provider value={open}>{children}</OpenAccountsPanelContext.Provider>
  );
}

export function useOpenAccountsPanel(): (() => void) | null {
  return useContext(OpenAccountsPanelContext);
}
