/**
 * THE FIRST SCREEN IN ONE READ (#2696). A cold load of the dashboard fires about twenty reads in
 * the same moment, and the backend answers them one after another on one event loop: the fan-out
 * buys no parallelism, only overhead per request. Here they travel as one request.
 *
 * HOW. The reads stay where they are: each widget's query keeps its own key, its own query function
 * and its own `get()`. On the first load of `/`, a `get()` of a path on `FIRST_SCREEN_PATHS` does
 * not go out at once: every such read made in the same task is collected (the reads of one render
 * start together), and the next task sends them as one `GET /first-screen?part=…`. Each read then
 * resolves with its own part — the bytes its route answers on its own (the backend dispatches each
 * part through that route; the golden test holds the two equal) — so each widget's cache entry is
 * filled under its own key exactly as its own request would have filled it.
 *
 * UNTIL THE FIRST SCREEN IS IN. The reads of each task of the first load are bundled, until the first
 * screen settles (below); every read after that goes out on its own, so every later refetch, every
 * invalidation after a write and every other page use the per-widget routes as before. One send was
 * not enough: the shell reads preferences and region straight after the auth answer, before the
 * dashboard has rendered, so on a production build that one send carried those two and the
 * figures, a task or two later, all went out on their own (40 requests a first load).
 *
 * THE FIGURES SETTLE THE FIRST SCREEN, NOT THE BUNDLE. The app's shell makes some of the list's
 * reads before the dashboard has rendered (preferences and region, straight after the auth answer),
 * so the first bundle carries those two and the figures travel in a later one; settling on the first
 * bundle's answer released the cards below the fold in the same moment as the figures, and their
 * reads queued in front of them. So the first screen settles once every
 * figure read of the first load (`/api/v1/dashboard/…` on the list, bundled or not) is answered,
 * once the dashboard has rendered (`firstScreenRendered`); a dashboard that renders with every figure
 * fresh in the cache reads none and settles after that render, and a load without a dashboard at
 * `SETTLE_AT_THE_LATEST_MS`, as one that reads nothing did.
 *
 * NEVER WORSE THAN BEFORE. A bundle that fails in any way — a backend without the route (404), no
 * session (401), a network error, an answer of the wrong shape — and a part that is not a 200 send
 * those reads on their own, which then meet the route's own answer and its own handling (the 401
 * that signs out included), and so does its retry on this load. A read's deadline and the sign-out's
 * abort hold while it waits; a slow bundle is waited for as long as a read's deadline, not dropped
 * early for its reads to ask the backend a second time (`BUNDLE_DEADLINE_MS`).
 *
 * THE BOARD'S FIRST READS TOO. Once the first screen is in, the cards below the fold that have come
 * near mount together and read about fifteen routes in the same moment (19 requests a first load,
 * #2696). Each path on `BOARD_PATHS` is bundled the first time it is read, for `BOARD_WINDOW_MS`
 * after the first screen settles, the same way, but the reads of two frames as one bundle. A board read of
 * an address already asked, and every read after the window, goes out on its own, so a refetch or
 * an invalidation still reads its own route.
 *
 * THE BACKEND HOLDS THE SAME LISTS (`backend/app/api/v1/endpoints/first_screen.py`); a path the two
 * disagree on is answered 400 there and read on its own here.
 */

import { READ_DEADLINE_MS } from "./read-deadline";

const BUNDLE_PATH = "/api/v1/first-screen";

/** @internal Exported for its test. */
export const FIRST_SCREEN_PATHS: ReadonlySet<string> = new Set([
  "/api/v1/preferences",
  "/api/v1/region",
  "/api/v1/system/config",
  "/api/v1/accounts",
  "/api/v1/transactions/date-range",
  "/api/v1/activity/recent",
  "/api/v1/sync/status",
  "/api/v1/questions/strip",
  "/api/v1/dashboard/alerts",
  "/api/v1/dashboard/insights",
  "/api/v1/dashboard/safe-to-spend",
  "/api/v1/assets",
  "/api/v1/dashboard/summary",
  "/api/v1/dashboard/first-whole-month",
  "/api/v1/dashboard/net-worth-history",
  "/api/v1/dashboard/net-worth-entries",
  "/api/v1/system/fx/rates",
  "/api/v1/categories",
  "/api/v1/dashboard/financial-health",
  "/api/v1/dashboard/categories",
  "/api/v1/dashboard/daily-spend",
]);

/** The reads of the board's cards below the fold (#2696): bundled once each, just after the first
 *  screen settles. Not the update check, which waits on GitHub and would hold the whole bundle.
 *  @internal Exported for its test. */
export const BOARD_PATHS: ReadonlySet<string> = new Set([
  "/api/v1/accounts/summary",
  "/api/v1/transactions",
  "/api/v1/transactions/summary",
  "/api/v1/dashboard/recurring",
  "/api/v1/dashboard/forecast",
  "/api/v1/dashboard/income-sources",
  "/api/v1/dashboard/savings-goals",
  "/api/v1/dashboard/currency-exposure",
  "/api/v1/dashboard/multi-category-trend",
  "/api/v1/dashboard/cashflow",
  "/api/v1/investments",
  "/api/v1/investments/summary",
  "/api/v1/budgets/envelopes",
]);

/** How long after the first screen settles the board's first reads are still bundled: the cards
 *  that came near mount in the frames after it; one scrolled to later reads on its own. */
const BOARD_WINDOW_MS = 5_000;

/** The longest the board's bundle waits for its two frames (a hidden tab draws none). */
const BOARD_GATHER_MS = 300;

/** The first screen's figures: until each of their reads of the first load is answered, the cards
 *  below the fold wait. */
const FIGURES = "/api/v1/dashboard/";

/** The backend's cap on parts (`MAX_PARTS`); a read past it goes out on its own. */
const MAX_PARTS = 32;
/** The longest the cards below the fold are held back: a load of `/` that makes no first-screen
 *  read (the sign-in, a page that fails) or a bundle that hangs lets them load after this. */
const SETTLE_AT_THE_LATEST_MS = 5_000;
/** The bundle's own deadline: a read's own (`READ_DEADLINE_MS`, 15 s), no shorter. It was 8 s, after
 *  which the bundle was dropped and its reads went out on their own; but the backend goes on
 *  answering a dropped request, so on a slow box every slow bundle became its work twice, the reads
 *  ran out of time in turn, and their retries piled on (a first load under load: 56-61 requests, 20
 *  or more out at once, still busy after 20 s). Its reads now wait for it as long as they would for
 *  their own route; one whose deadline passes fails as that read would, and its retry reads the
 *  route (`unanswered`). */
const BUNDLE_DEADLINE_MS = READ_DEADLINE_MS;

/** What a waiting read gets: its part's body, or `null` when it is to be read on its own. */
type Part = { body: unknown } | null;

type Entry = { part: string; waiters: Array<(part: Part) => void> };

let armed = typeof window !== "undefined" && window.location.pathname === "/";
let pending: Map<string, Entry> | null = null;
let settled = !armed;
/** Until when the board's first reads are bundled (`Date.now()`); 0 while the first screen loads. */
let boardUntil = 0;
/** The board's addresses already asked on this load: each is bundled once. */
const boardAsked = new Set<string>();
/** The addresses a bundle of this load did not answer: their retry reads its own route, at once. */
const unanswered = new Set<string>();
/** The bundles on their way: a later task's may leave before an earlier one is answered. */
const inFlight = new Set<AbortController>();
/** Figure reads of the first load still out; whether the dashboard has committed its first render. */
let figuresOut = 0;
let rendered = false;
/** Bumped by the test seam's re-arm, so a read or a settle of an earlier arming changes nothing. */
let generation = 0;
const listeners = new Set<() => void>();

function settle(): void {
  // Settled is the end of the first load: a read made later goes out on its own, the sign-in's too.
  armed = false;
  if (settled) return;
  settled = true;
  boardUntil = Date.now() + BOARD_WINDOW_MS;
  listeners.forEach((listener) => listener());
}

if (armed) setTimeout(settle, SETTLE_AT_THE_LATEST_MS);

/** Whether the first screen's figures have been answered (or there were none to wait for): the cards
 *  below the fold wait for it, so their reads do not queue in front of the figures on screen. */
export function firstScreenSettled(): boolean {
  return settled;
}

export function subscribeFirstScreen(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** No bundle from here on, and nothing waits for one (the unit tests' default: a test reads its own
 *  routes one by one, as every page but the first load of `/` does).
 *  @internal Test seam (#2696): the unit tests stop the bundle so each reads its routes alone. */
export function stopFirstScreen(): void {
  armed = false;
  settle();
  boardUntil = 0;
}

/** The sign-out drops the bundles on their way (`abortPendingReads`, #1379); its waiting reads are
 *  dropped by their own signals. */
export function abortFirstScreen(): void {
  inFlight.forEach((controller) => controller.abort());
}

/** Arm the first load again.
 *  @internal Test seam (#2696): first-screen.test.ts arms the bundle a test reads. */
export function armFirstScreenForTest(): void {
  armed = true;
  pending = null;
  settled = false;
  boardUntil = 0;
  boardAsked.clear();
  unanswered.clear();
  figuresOut = 0;
  rendered = false;
  generation += 1;
}

/**
 * The dashboard has committed its first render (its own effect, which runs after its cards'): every
 * figure read its cards make on mount has started by now. With none out, as on a reload while every
 * figure is still fresh in the cache, the first screen is in; else the last figure's answer settles it.
 */
export function firstScreenRendered(): void {
  if (settled || rendered) return;
  rendered = true;
  if (figuresOut === 0) settleAfterPaint();
}

/**
 * A read of `url` has started: when it is one of the first load's figure reads, the first screen
 * waits for it, and the returned function says it ended (answered, refused or dropped). `null` for
 * every other read.
 */
export function firstScreenRead(url: URL): (() => void) | null {
  if (settled || typeof window === "undefined" || window.location.pathname !== "/") return null;
  if (!FIRST_SCREEN_PATHS.has(url.pathname) || !url.pathname.startsWith(FIGURES)) return null;
  figuresOut += 1;
  const armedAs = generation;
  let ended = false;
  return () => {
    if (ended || armedAs !== generation) return;
    ended = true;
    figuresOut -= 1;
    if (figuresOut === 0 && rendered) settleAfterPaint();
  };
}

async function send(entries: Map<string, Entry>): Promise<void> {
  const list = [...entries.values()];
  // A read made twice gets a copy of its own, as two fetches would: no cache entry shares an object.
  const answer = (parts: Part[]) =>
    list.forEach((entry, i) => {
      if (!parts[i]) unanswered.add(entry.part);
      entry.waiters.forEach((resolve, w) => {
        const part = parts[i] ?? null;
        resolve(part && w > 0 ? { body: structuredClone(part.body) } : part);
      });
    });
  const url = new URL(BUNDLE_PATH, window.location.origin);
  list.forEach((entry) => url.searchParams.append("part", entry.part));
  const controller = new AbortController();
  inFlight.add(controller);
  const deadline = setTimeout(() => controller.abort(), BUNDLE_DEADLINE_MS);
  try {
    const res = await fetch(url.toString(), { credentials: "include", signal: controller.signal });
    const parsed: unknown = res.ok ? await res.json() : null;
    const parts = (parsed as { parts?: unknown } | null)?.parts;
    if (!Array.isArray(parts) || parts.length !== list.length) {
      answer([]);
      return;
    }
    answer(
      parts.map((p: unknown) => {
        const part = p as { status?: unknown; body?: unknown } | null;
        return part && part.status === 200 && "body" in part ? { body: part.body } : null;
      }),
    );
  } catch {
    answer([]);
  } finally {
    clearTimeout(deadline);
    inFlight.delete(controller);
  }
}

/** The cards below the fold mount after the frame that draws the first screen's figures, not in
 *  the same render: the waiting reads hand their answers on in a later task, and mounting the
 *  board first made the figures on screen wait for it. */
function settleAfterPaint(): void {
  // A figure read that starts in the frame before is waited for too.
  const armedAs = generation;
  const settleIfDone = () => {
    if (figuresOut === 0 && armedAs === generation) settle();
  };
  if (typeof requestAnimationFrame === "undefined") {
    setTimeout(settleIfDone, 0);
    return;
  }
  requestAnimationFrame(() => setTimeout(settleIfDone, 0));
}

function flush(): void {
  // Still armed: a later task's reads of the first load make a bundle of their own (until `settle`).
  const entries = pending;
  pending = null;
  if (entries && entries.size > 0) void send(entries);
  else settle();
}

/**
 * The part a read of `url` will be answered from, or `null` when it goes out on its own now.
 * The promise resolves with `null` too when the bundle could not answer it, and rejects when
 * `signal` aborts first (the read's deadline or the sign-out), the way a fetch would.
 */
export function firstScreenPart(url: URL, signal: AbortSignal): Promise<Part> | null {
  if (typeof window === "undefined" || window.location.pathname !== "/") return null;
  if (url.origin !== window.location.origin) return null;
  const part = url.pathname + url.search;
  // A bundle that could not answer this address once is not asked again: the retry goes to the route.
  if (unanswered.has(part)) return null;
  if (armed) {
    if (!FIRST_SCREEN_PATHS.has(url.pathname)) return null;
  } else {
    // The board's first reads, once each, just after the first screen is in.
    if (!BOARD_PATHS.has(url.pathname) || Date.now() > boardUntil) return null;
    if (!pending?.has(part)) {
      if (boardAsked.has(part)) return null;
      boardAsked.add(part);
    }
  }
  if (pending === null) {
    pending = new Map();
    const armedAs = generation;
    const waiting = pending;
    // Once: the frames and the timer below race, and a later bundle's Map is not this one's.
    const send = () => armedAs === generation && pending === waiting && flush();
    // The board's cards come near over the frames after the first screen settles (their own
    // renders, the observer that tells them they are near): its bundle waits two frames for them, so
    // on a slow box they do not leave as three or four bundles a few milliseconds apart. Never more
    // than `BOARD_GATHER_MS`: a hidden tab draws no frame, and its board must not wait to be shown.
    if (armed || typeof requestAnimationFrame === "undefined") setTimeout(send, 0);
    else {
      requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(send, 0)));
      setTimeout(send, BOARD_GATHER_MS);
    }
  }
  let entry = pending.get(part);
  if (!entry) {
    if (pending.size >= MAX_PARTS) return null;
    entry = { part, waiters: [] };
    pending.set(part, entry);
  }
  const waiters = entry.waiters;
  return new Promise<Part>((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    const onAbort = () => {
      // Its retry reads the route: a bundle still out may be the slow one it waited for.
      unanswered.add(part);
      reject(signal.reason);
    };
    signal.addEventListener("abort", onAbort, { once: true });
    waiters.push((p) => {
      signal.removeEventListener("abort", onAbort);
      resolve(p);
    });
  });
}
