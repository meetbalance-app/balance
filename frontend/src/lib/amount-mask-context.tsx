"use client";

import { useSyncExternalStore } from "react";

import { areAmountsCovered, subscribeAmountsCovered } from "./amount-mask";

/**
 * The covered state as an external store, for the one control that shows it (#1090). The
 * FIGURES do not read this: they are formatted by `utils.ts`, which reads the flag directly, and
 * the I18n provider re-renders every reader of `useT` when the flag changes — the same route a
 * language switch takes — so a screen redraws its amounts the moment the eye is pressed. The
 * server snapshot is "not covered": the flag is a moment in one tab, and the server has none.
 */
export function useAmountsCovered(): boolean {
  return useSyncExternalStore(subscribeAmountsCovered, areAmountsCovered, () => false);
}
