"use client";

import { useEffect, useState } from "react";

/**
 * The value once it has stopped changing for `delayMs` — what a search sends, so a word typed
 * letter by letter is one request and not one per letter (#1389).
 *
 * The first value comes back at once: a search that arrives with the screen — from a link, from
 * the session's memory — is not held back for the delay.
 */
export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return settled;
}
