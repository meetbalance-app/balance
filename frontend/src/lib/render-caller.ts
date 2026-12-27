import { timingSafeEqual } from "node:crypto";

/**
 * WHO MAY ASK THE FRONTEND TO RENDER (#1351).
 *
 * The routes under `/render/` are called server-to-server: the backend's report renderer posts to
 * them over loopback (`services/report_pdf_renderer.py`). They run inside the frontend process, and
 * the frontend proxy only guards `/api`, so they answered anyone who could reach the listener —
 * measured from another machine on the LAN, without a cookie: `report-pdf` ran its handler, and
 * `period-label` answered 200. `report-pdf` puts the caller's HTML into a Chromium that runs
 * without a sandbox, in the process that holds the app's environment.
 *
 * The caller now proves itself with the machine `API_TOKEN` as a bearer, which the backend holds
 * and a browser never does, compared in constant time. An install without a token (development, the
 * test runner) keeps the old behaviour outside production; in production the backend refuses to
 * start without one, so there is always a token to check.
 */
export function renderCallerAllowed(request: Request): boolean {
  const token = (process.env.API_TOKEN ?? "").trim();
  if (!token) return process.env.NODE_ENV !== "production";
  const given = Buffer.from(request.headers.get("authorization") ?? "");
  const expected = Buffer.from(`Bearer ${token}`);
  return given.length === expected.length && timingSafeEqual(given, expected);
}

/**
 * AT MOST TWO CHROMIUMS AT ONCE (#1351). Every accepted POST launches a browser; without a limit a
 * burst of requests is a burst of browsers. Two covers a scheduled send beside an on-demand export.
 */
const MAX_RENDERS = 2;
let running = 0;

/** Take a render slot, or `false` when two renders are already running (answer 429 then). */
export function tryAcquireRenderSlot(): boolean {
  if (running >= MAX_RENDERS) return false;
  running += 1;
  return true;
}

/** Give the slot back — in the route's `finally`, so a failed render frees it as well. */
export function releaseRenderSlot(): void {
  running = Math.max(0, running - 1);
}
