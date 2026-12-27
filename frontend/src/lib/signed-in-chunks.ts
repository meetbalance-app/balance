/**
 * THE SIGNED-IN APP'S JAVASCRIPT, FETCHED WHEN IT IS NEEDED AND NOT BEFORE.
 *
 * The auth gate keeps the signed-in layout and the dashboard out of the first download, so the
 * sign-in form appears without them. Each lazy boundary hands its loader in here, and the gate
 * starts them all at once (side by side, rather than the layout first and the page it renders
 * after it): at mount when this browser held a signed-in session's answers, the moment the auth
 * answer says signed in, or on the sign-in screen once the page has loaded and the browser is
 * idle, so a sign-in does not wait for them either. A loader handed in
 * after the start runs at once. A failed fetch is left to the boundary, which asks again when it
 * renders.
 */
type Loader = () => Promise<unknown>;

const waiting = new Set<Loader>();
let started = false;

function run(load: Loader): void {
  load().catch(() => {});
}

export function preloadWhenSignedIn(load: Loader): void {
  if (started) run(load);
  else waiting.add(load);
}

export function startSignedInPreloads(): void {
  if (started) return;
  started = true;
  for (const load of waiting) run(load);
  waiting.clear();
}

/** Whether this browser held a signed-in session's answers when the page opened: the persisted
 *  query cache (`components/providers.tsx`) holds queries only while signed in, and a start that
 *  finds itself signed out empties it (`lib/auth/sign-out-purge.ts`). Only a hint for WHEN to
 *  fetch, so a returning reader's dashboard does not wait for the auth answer before its chunks
 *  start; what the gate shows is still decided by that answer alone. */
export function heldSignedInAnswers(): boolean {
  try {
    const raw = window.localStorage.getItem("balance-rq-cache");
    if (!raw) return false;
    const queries = (JSON.parse(raw) as { clientState?: { queries?: unknown } }).clientState
      ?.queries;
    return Array.isArray(queries) && queries.length > 0;
  } catch {
    return false;
  }
}

/** Starts them after the window's `load` and then an idle moment, so the sign-in screen's own load
 *  never shares the line with them. Returns the cancel for an effect's cleanup. */
export function startSignedInPreloadsWhenIdle(): () => void {
  let idleId: number | null = null;
  let timerId: number | null = null;
  const idle = () => {
    if (typeof window.requestIdleCallback === "function") {
      idleId = window.requestIdleCallback(startSignedInPreloads, { timeout: 2000 });
    } else {
      timerId = window.setTimeout(startSignedInPreloads, 200);
    }
  };
  if (document.readyState === "complete") idle();
  else window.addEventListener("load", idle, { once: true });
  return () => {
    window.removeEventListener("load", idle);
    if (idleId !== null) window.cancelIdleCallback(idleId);
    if (timerId !== null) window.clearTimeout(timerId);
  };
}

/**
 * The module's state back to a fresh page.
 *
 * @internal Test seam: the module keeps one start per page, and each test is a page of its own.
 */
export function resetSignedInPreloadsForTest(): void {
  waiting.clear();
  started = false;
}
