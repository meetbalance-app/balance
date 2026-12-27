/**
 * The ground's curve, switched from the dashboard's own dialog.
 *
 * IT LIVES ON THE DOCUMENT RATHER THAN IN REACT STATE, and that is the whole reason this module
 * is two lines. The curve is painted by `body`'s background in `globals.css` — it is behind every
 * screen, not only the dashboard — so the switch has to reach a place every screen shares. A
 * data attribute on `body` is that place, and one CSS rule reads it.
 *
 * The matching no-flash script is in `app/layout.tsx`: it sets the same attribute from storage
 * before the first paint, so a reader who turned the curve on never sees the plain page first.
 */
/**
 * Where the dashboard's whole board — cards, columns, sizes, and this curve — is mirrored.
 *
 * IT LIVES HERE RATHER THAN IN THE HOOK, and that is a rule about module boundaries rather than
 * tidiness. `app/layout.tsx` is a SERVER component and needs this string to write the no-flash
 * script; `use-dashboard-config.ts` is `"use client"`. A server component that imports a value
 * from a client module gets a client REFERENCE, not the value — so the string interpolated into
 * the script read `localStorage.getItem(undefined)`, the read threw, the `catch` swallowed it,
 * and the curve came back on every load with nothing to see anywhere. Measured on the review
 * instance, 12 September 2026. This module carries no directive, so both sides get the string.
 */
export const STORAGE_KEY = "balance.dashboard.config";

/**
 * The config version from which a stored `ground: true` means what it says.
 *
 * OFF IS THE DEFAULT since 13 September 2026 — the owner's decision, for a fresh install AND for
 * every existing reader on the update that carries it. Before v8 the field defaulted to ON, so a
 * blob saved under an older version holds `true` for everyone who never opened the switch. Read
 * that as ON and the one-time switch-off would reach nobody. So only a `true` written at this
 * version or later counts; the hook migrates anything older to OFF exactly once and writes the
 * new version back.
 *
 * It lives here beside `STORAGE_KEY`, for the same reason: the no-flash script in
 * `app/layout.tsx` has to apply the SAME rule before the first paint, and a server component
 * cannot read a value out of the `"use client"` hook.
 */
export const GROUND_OFF_BY_DEFAULT_SINCE = 8;

export function applyGround(on: boolean): void {
  if (typeof document === "undefined") return;
  document.body.dataset.grond = on ? "on" : "off";
}
