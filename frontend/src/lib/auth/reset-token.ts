/**
 * THE RESET LINK'S TOKEN. A hosted tenant knows no email address; the hosting side does, mints a
 * one-time token on the host and mails `https://<host>/reset-password#token=<token>`. A fragment,
 * as the welcome link's setup token (`setup-token.ts`): a browser never sends it, so no proxy,
 * access log or Referer sees it.
 *
 * The token is taken out of the address bar at once, kept in this tab's session storage for a
 * reload, sent only in the body of the two reset calls, and dropped once it is spent or refused.
 * It is never logged and never shown.
 */

const STORAGE_KEY = "balance.reset-token";
const FRAGMENT = /^#token=([A-Za-z0-9_-]{32,128})$/;

// Where session storage refuses (a private window that has it off), the tab still holds it here.
let held: string | null = null;

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

/** Move a token in the address bar's fragment into this tab, and take it out of the address bar. */
function captureResetToken(): void {
  if (typeof window === "undefined") return;
  const match = FRAGMENT.exec(window.location.hash);
  if (!match) return;
  const token = match[1] ?? "";
  held = token;
  try {
    storage()?.setItem(STORAGE_KEY, token);
  } catch {
    /* storage full or refused: `held` keeps it for this page */
  }
  const { pathname, search } = window.location;
  window.history.replaceState(window.history.state, "", pathname + search);
}

/** The token this tab holds, or null. */
export function resetToken(): string | null {
  captureResetToken();
  if (held !== null) return held;
  try {
    return storage()?.getItem(STORAGE_KEY) ?? null;
  } catch {
    return null;
  }
}

/** Spent or refused: the tab keeps no copy. */
export function forgetResetToken(): void {
  held = null;
  try {
    storage()?.removeItem(STORAGE_KEY);
  } catch {
    /* nothing kept */
  }
}
