/**
 * Where the board's resting state (her "Zen") is mirrored, and what a stored value means.
 *
 * ZEN IS THE DEFAULT since 13 September 2026 — the owner's decision, for a fresh install. So the
 * key being ABSENT reads as Zen, and only an explicit "0" — written by the pill's "Everything"
 * half — reads as the full board. The rule is a function here rather than a comparison typed at
 * each reader, because there are three readers (the provider's first read, the cross-device
 * reconcile, and the no-flash stamp in `app/layout.tsx`) and a `=== "1"` left standing at one of
 * them would read a fresh install as full there and as Zen everywhere else.
 *
 * IT LIVES HERE RATHER THAN IN THE HOOK for the reason `lib/ground.ts` gives: `app/layout.tsx` is
 * a SERVER component and needs the key to write the stamp before the first paint; a server
 * component that imports a value out of the `"use client"` hook gets a client reference, not the
 * string. This module carries no directive, so both sides get the value.
 */
export const REST_STORAGE_KEY = "balance.dashboard.rest";

/** Absent and anything but "0" is Zen; "0" is the full board. */
export function restFromStored(value: string | null): boolean {
  return value !== "0";
}
